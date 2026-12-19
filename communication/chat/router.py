"""FastAPI REST and WebSocket router for Module B – Private and Group Chat."""

import logging
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from sqlalchemy.orm import Session

from communication.chat.schemas import (
    AttachmentUrlResponse,
    ConversationResponse,
    CreateConversationRequest,
    MessageResponse,
    ReadStatusResponse,
    SendMessageRequest,
)
from communication.chat.service import ChatService
from communication.chat.ws_manager import chat_connection_manager
from communication.contracts.mocks import get_storage_port
from communication.contracts.ports import StoragePort
from communication.shared.auth import (
    CurrentUser,
    WsAuthenticator,
    get_active_user,
    get_ws_authenticator,
)
from communication.shared.database import get_db
from communication.shared.exceptions import Member4Error

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["Chat"])


def get_chat_service(
    db: Session = Depends(get_db),
    storage_port: StoragePort = Depends(get_storage_port),
) -> ChatService:
    return ChatService(db=db, storage_port=storage_port)


@router.post(
    "/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def get_or_create_exchange_conversation(
    payload: CreateConversationRequest,
    current_user: CurrentUser = Depends(get_active_user),
    service: ChatService = Depends(get_chat_service),
) -> ConversationResponse:
    """Open or retrieve the private (2-person) or group (3+ person) chat for an exchange."""
    return service.get_or_create_conversation(payload.exchange_id, actor=current_user)


@router.get("/conversations", response_model=list[ConversationResponse])
def list_my_conversations(
    current_user: CurrentUser = Depends(get_active_user),
    service: ChatService = Depends(get_chat_service),
) -> list[ConversationResponse]:
    """List conversations that the authenticated user belongs to."""
    return service.list_conversations(actor=current_user)


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=list[MessageResponse],
)
def get_conversation_messages(
    conversation_id: UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: CurrentUser = Depends(get_active_user),
    service: ChatService = Depends(get_chat_service),
) -> list[MessageResponse]:
    """Retrieve persistent message history (restricted to conversation members)."""
    return service.get_message_history(
        conversation_id, actor=current_user, limit=limit, offset=offset
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def send_chat_message(
    conversation_id: UUID,
    payload: SendMessageRequest,
    current_user: CurrentUser = Depends(get_active_user),
    service: ChatService = Depends(get_chat_service),
) -> MessageResponse:
    """Persist a text message and broadcast it over WebSockets to connected members."""
    msg = service.send_text_message(
        conversation_id,
        actor=current_user,
        message_text=payload.message_text,
        client_message_id=payload.client_message_id,
    )
    await chat_connection_manager.broadcast(
        conversation_id,
        {"event": "chat.message", "data": msg.model_dump(mode="json")},
    )
    return msg


@router.post(
    "/conversations/{conversation_id}/read",
    response_model=ReadStatusResponse,
)
def mark_conversation_as_read(
    conversation_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ChatService = Depends(get_chat_service),
) -> ReadStatusResponse:
    """Mark all messages in the conversation as read for the authenticated user."""
    return service.mark_conversation_read(conversation_id, actor=current_user)


@router.post(
    "/conversations/{conversation_id}/attachments",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_chat_image(
    conversation_id: UUID,
    file: UploadFile = File(...),
    caption: str | None = Form(default=None),
    current_user: CurrentUser = Depends(get_active_user),
    service: ChatService = Depends(get_chat_service),
) -> MessageResponse:
    """Upload a validated JPEG/PNG/WebP image to Supabase Storage and post a message."""
    content = await file.read()
    msg = service.upload_image_attachment(
        conversation_id,
        actor=current_user,
        content=content,
        content_type=file.content_type or "",
        caption=caption,
    )
    await chat_connection_manager.broadcast(
        conversation_id,
        {"event": "chat.image", "data": msg.model_dump(mode="json")},
    )
    return msg


@router.get(
    "/conversations/{conversation_id}/messages/{message_id}/attachment-url",
    response_model=AttachmentUrlResponse,
)
def get_attachment_preview_url(
    conversation_id: UUID,
    message_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ChatService = Depends(get_chat_service),
) -> AttachmentUrlResponse:
    """Generate a short-lived signed URL for an authorized conversation member."""
    return service.get_authorized_attachment_url(
        conversation_id, message_id, actor=current_user
    )


@router.websocket("/ws/{conversation_id}")
async def chat_websocket_endpoint(
    websocket: WebSocket,
    conversation_id: UUID,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
    storage_port: StoragePort = Depends(get_storage_port),
    ws_authenticator: WsAuthenticator = Depends(get_ws_authenticator),
) -> None:
    """Authenticated WebSocket channel for real-time private and group exchange chat."""
    service = ChatService(db=db, storage_port=storage_port)
    try:
        current_user = ws_authenticator(token)
        service.verify_membership(conversation_id, current_user.user_id)
    except Member4Error as exc:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason=exc.detail)
        return

    await chat_connection_manager.connect(conversation_id, current_user.user_id, websocket)
    try:
        while True:
            incoming = await websocket.receive_json()
            text = str(incoming.get("message_text", ""))
            client_msg_id = incoming.get("client_message_id")
            try:
                saved = service.send_text_message(
                    conversation_id,
                    actor=current_user,
                    message_text=text,
                    client_message_id=client_msg_id,
                )
            except Member4Error as exc:
                await websocket.send_json(
                    {"event": "chat.error", "error_code": exc.error_code, "detail": exc.detail}
                )
                continue

            await chat_connection_manager.broadcast(
                conversation_id,
                {"event": "chat.message", "data": saved.model_dump(mode="json")},
            )
    except WebSocketDisconnect:
        chat_connection_manager.disconnect(conversation_id, websocket)
        logger.debug("WebSocket disconnected cleanly from %s", conversation_id)
    except Exception:
        chat_connection_manager.disconnect(conversation_id, websocket)
        logger.exception("Unexpected WebSocket error in conversation %s", conversation_id)

