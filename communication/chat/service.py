"""Business logic for Module B – Private and Group Chat."""

import logging
from datetime import timezone
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from communication.chat.models import Conversation, ConversationMember, Message
from communication.chat.schemas import (
    AttachmentUrlResponse,
    ConversationMemberResponse,
    ConversationResponse,
    MessageResponse,
    ReadStatusResponse,
)
from communication.contracts.ports import StoragePort
from communication.exchange_lifecycle.models import ExchangeCycle
from communication.notifications.dispatcher import notification_dispatcher
from communication.shared.auth import CurrentUser
from communication.shared.config import settings
from communication.shared.database import utc_now
from communication.shared.enums import (
    ConversationType,
    MessageType,
    NotificationEventType,
)
from communication.shared.exceptions import (
    BusinessRuleError,
    ExternalServiceError,
    NotFoundError,
    UnauthorizedParticipantError,
)
from communication.shared.uploads import validate_image_content

logger = logging.getLogger(__name__)


def _as_utc(dt):
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class ChatService:
    """Handles conversation authorization, persistence, image validation, and notifications."""

    def __init__(self, db: Session, storage_port: StoragePort) -> None:
        self.db = db
        self.storage_port = storage_port

    def _load_conversation(self, conversation_id: UUID) -> Conversation:
        stmt = (
            select(Conversation)
            .options(selectinload(Conversation.members))
            .where(Conversation.conversation_id == conversation_id)
            .execution_options(populate_existing=True)
        )
        conv = self.db.scalar(stmt)
        if conv is None:
            raise NotFoundError(f"Conversation '{conversation_id}' not found.")
        return conv

    def _require_member(
        self, conversation: Conversation, user_id: UUID
    ) -> ConversationMember:
        for member in conversation.members:
            if member.user_id == user_id:
                return member
        raise UnauthorizedParticipantError(
            "You are not authorized to access this exchange conversation."
        )

    def _count_unread(self, conversation_id: UUID, member: ConversationMember) -> int:
        """Compute unread count directly in SQL without loading message rows into Python."""
        conditions = [
            Message.conversation_id == conversation_id,
            Message.sender_id != member.user_id,
        ]
        if member.last_read_at is not None:
            conditions.append(Message.created_at > member.last_read_at)
        return self.db.scalar(select(func.count()).select_from(Message).where(*conditions)) or 0

    def _to_conversation_response(
        self, conversation: Conversation, member: ConversationMember
    ) -> ConversationResponse:
        return ConversationResponse(
            conversation_id=conversation.conversation_id,
            exchange_id=conversation.exchange_id,
            conversation_type=ConversationType(conversation.conversation_type),
            created_at=conversation.created_at,
            members=[ConversationMemberResponse.model_validate(m) for m in conversation.members],
            unread_count=self._count_unread(conversation.conversation_id, member),
        )

    def _to_message_response(self, message: Message) -> MessageResponse:
        preview_url: str | None = None
        if message.attachment_path:
            preview_url = self.storage_port.generate_signed_url(
                bucket=settings.supabase_storage_chat_bucket,
                storage_path=message.attachment_path,
                expires_in_seconds=300,
            )
        return MessageResponse(
            message_id=message.message_id,
            conversation_id=message.conversation_id,
            sender_id=message.sender_id,
            message_type=MessageType(message.message_type),
            message_text=message.message_text,
            attachment_path=message.attachment_path,
            attachment_content_type=message.attachment_content_type,
            attachment_size_bytes=message.attachment_size_bytes,
            attachment_preview_url=preview_url,
            client_message_id=message.client_message_id,
            created_at=message.created_at,
        )

    # --- Conversation operations ---

    def get_or_create_conversation(
        self, exchange_id: UUID, actor: CurrentUser
    ) -> ConversationResponse:
        exchange = self.db.scalar(
            select(ExchangeCycle)
            .options(selectinload(ExchangeCycle.participants))
            .where(ExchangeCycle.exchange_id == exchange_id)
        )
        if exchange is None:
            raise NotFoundError(f"Exchange '{exchange_id}' not found.")

        participant_ids = [p.user_id for p in exchange.participants]
        if actor.user_id not in participant_ids:
            raise UnauthorizedParticipantError(
                "Only participants of this exchange can access its conversation."
            )

        existing = self.db.scalar(
            select(Conversation)
            .options(selectinload(Conversation.members))
            .where(Conversation.exchange_id == exchange_id)
        )
        if existing is not None:
            member = self._require_member(existing, actor.user_id)
            return self._to_conversation_response(existing, member)

        conv_type = (
            ConversationType.PRIVATE
            if exchange.participant_count == 2
            else ConversationType.GROUP
        )
        conversation = Conversation(
            exchange_id=exchange.exchange_id,
            conversation_type=conv_type.value,
        )
        for uid in participant_ids:
            conversation.members.append(ConversationMember(user_id=uid))

        self.db.add(conversation)
        self.db.commit()
        conversation = self._load_conversation(conversation.conversation_id)
        member = self._require_member(conversation, actor.user_id)
        return self._to_conversation_response(conversation, member)

    def list_conversations(self, actor: CurrentUser) -> list[ConversationResponse]:
        stmt = (
            select(Conversation)
            .options(selectinload(Conversation.members))
            .join(ConversationMember)
            .where(ConversationMember.user_id == actor.user_id)
            .order_by(Conversation.created_at.desc())
        )
        conversations = self.db.scalars(stmt).unique().all()
        results: list[ConversationResponse] = []
        for conv in conversations:
            member = self._require_member(conv, actor.user_id)
            results.append(self._to_conversation_response(conv, member))
        return results

    def verify_membership(self, conversation_id: UUID, user_id: UUID) -> Conversation:
        """Validate that user_id belongs to conversation_id (used by WebSocket handler)."""
        conversation = self._load_conversation(conversation_id)
        self._require_member(conversation, user_id)
        return conversation

    # --- Messages ---

    def send_text_message(
        self,
        conversation_id: UUID,
        actor: CurrentUser,
        message_text: str,
        client_message_id: str | None = None,
    ) -> MessageResponse:
        conversation = self._load_conversation(conversation_id)
        member = self._require_member(conversation, actor.user_id)

        cleaned_text = message_text.strip()
        if not cleaned_text:
            raise BusinessRuleError("Message text cannot be empty.")

        # Safe duplicate submission handling via client_message_id
        if client_message_id:
            duplicate = self.db.scalar(
                select(Message).where(
                    Message.conversation_id == conversation_id,
                    Message.sender_id == actor.user_id,
                    Message.client_message_id == client_message_id,
                )
            )
            if duplicate is not None:
                return self._to_message_response(duplicate)

        msg = Message(
            conversation_id=conversation_id,
            sender_id=actor.user_id,
            message_type=MessageType.TEXT.value,
            message_text=cleaned_text,
            client_message_id=client_message_id,
        )
        self.db.add(msg)
        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            if client_message_id:
                existing = self.db.scalar(
                    select(Message).where(
                        Message.conversation_id == conversation_id,
                        Message.sender_id == actor.user_id,
                        Message.client_message_id == client_message_id,
                    )
                )
                if existing is not None:
                    return self._to_message_response(existing)
            raise

        member.last_read_at = msg.created_at

        other_members = [m.user_id for m in conversation.members if m.user_id != actor.user_id]
        notification_dispatcher.notify_users(
            self.db,
            user_ids=other_members,
            event_type=NotificationEventType.NEW_CHAT_MESSAGE,
            content="You received a new chat message in your exchange conversation.",
            exchange_id=conversation.exchange_id,
            conversation_id=conversation.conversation_id,
            dedup_key_prefix=f"chat_msg:{msg.message_id}",
        )

        self.db.commit()
        return self._to_message_response(msg)

    def get_message_history(
        self,
        conversation_id: UUID,
        actor: CurrentUser,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MessageResponse]:
        conversation = self._load_conversation(conversation_id)
        self._require_member(conversation, actor.user_id)

        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
            .offset(offset)
            .limit(min(max(limit, 1), 200))
        )
        messages = self.db.scalars(stmt).all()
        return [self._to_message_response(m) for m in messages]

    def mark_conversation_read(
        self, conversation_id: UUID, actor: CurrentUser
    ) -> ReadStatusResponse:
        conversation = self._load_conversation(conversation_id)
        member = self._require_member(conversation, actor.user_id)
        now = utc_now()
        member.last_read_at = now
        self.db.commit()
        return ReadStatusResponse(
            conversation_id=conversation_id,
            user_id=actor.user_id,
            last_read_at=now,
            unread_count=0,
        )

    # --- Secure Image Attachments (Supabase Storage) ---

    def upload_image_attachment(
        self,
        conversation_id: UUID,
        actor: CurrentUser,
        *,
        content: bytes,
        content_type: str,
        caption: str | None = None,
    ) -> MessageResponse:
        conversation = self._load_conversation(conversation_id)
        member = self._require_member(conversation, actor.user_id)

        ext = validate_image_content(content, content_type, settings.max_image_size_bytes)

        storage_path = (
            f"exchanges/{conversation.exchange_id}/"
            f"conversations/{conversation.conversation_id}/{uuid4()}.{ext}"
        )
        try:
            stored = self.storage_port.upload_file(
                bucket=settings.supabase_storage_chat_bucket,
                storage_path=storage_path,
                content=content,
                content_type=content_type.split(";")[0].strip().lower(),
            )
        except Exception as exc:
            logger.exception("Chat image upload to storage failed for conversation %s", conversation_id)
            raise ExternalServiceError(
                "Failed to upload image attachment to secure storage."
            ) from exc

        msg = Message(
            conversation_id=conversation_id,
            sender_id=actor.user_id,
            message_type=MessageType.IMAGE.value,
            message_text=caption.strip() if caption else None,
            attachment_path=stored.storage_path,
            attachment_content_type=stored.content_type,
            attachment_size_bytes=stored.size_bytes,
        )
        self.db.add(msg)
        self.db.flush()

        member.last_read_at = msg.created_at

        other_members = [m.user_id for m in conversation.members if m.user_id != actor.user_id]
        notification_dispatcher.notify_users(
            self.db,
            user_ids=other_members,
            event_type=NotificationEventType.IMAGE_RECEIVED,
            content="A participant shared a new photo in your exchange conversation.",
            exchange_id=conversation.exchange_id,
            conversation_id=conversation.conversation_id,
            dedup_key_prefix=f"chat_img:{msg.message_id}",
        )

        self.db.commit()
        return self._to_message_response(msg)

    def get_authorized_attachment_url(
        self,
        conversation_id: UUID,
        message_id: UUID,
        actor: CurrentUser,
        expires_in_seconds: int = 300,
    ) -> AttachmentUrlResponse:
        conversation = self._load_conversation(conversation_id)
        self._require_member(conversation, actor.user_id)

        msg = self.db.scalar(
            select(Message).where(
                Message.message_id == message_id,
                Message.conversation_id == conversation_id,
            )
        )
        if msg is None or not msg.attachment_path:
            raise NotFoundError("Attachment not found in this conversation.")

        signed_url = self.storage_port.generate_signed_url(
            bucket=settings.supabase_storage_chat_bucket,
            storage_path=msg.attachment_path,
            expires_in_seconds=expires_in_seconds,
        )
        return AttachmentUrlResponse(
            message_id=msg.message_id,
            attachment_path=msg.attachment_path,
            signed_url=signed_url,
            expires_in_seconds=expires_in_seconds,
        )

