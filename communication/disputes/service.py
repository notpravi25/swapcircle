"""Service layer for Module E – Disputes, Evidence, Verified Misconduct, and Appeals."""

import logging
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from communication.contracts.ports import AccountModerationPort, StoragePort
from communication.disputes.models import (
    Dispute,
    DisputeEvidence,
    DisputeResponse,
    MisconductRecord,
    UserAppeal,
)
from communication.disputes.schemas import (
    AdminDisputeDecisionRequest,
    DisputeDetailResponse,
    DisputeEvidenceResponse,
    DisputeParticipantReplyResponse,
    MisconductRecordResponse,
    PublicMisconductRecordResponse,
    PublicMisconductSummaryResponse,
    ResolveAppealRequest,
    SubmitAppealRequest,
    SubmitDisputeRequest,
    SubmitDisputeResponseRequest,
    UserAppealResponse,
)
from communication.exchange_lifecycle.models import ExchangeCycle
from communication.history.recorder import record_exchange_event
from communication.notifications.dispatcher import notification_dispatcher
from communication.shared.auth import CurrentUser
from communication.shared.config import settings
from communication.shared.database import utc_now
from communication.shared.enums import (
    AppealStatus,
    DisputeCategory,
    DisputeStatus,
    ExchangeEventType,
    MisconductAction,
    NotificationEventType,
)
from communication.shared.exceptions import (
    BusinessRuleError,
    ConflictError,
    ExternalServiceError,
    ForbiddenError,
    InvalidStateTransitionError,
    NotFoundError,
    UnauthorizedParticipantError,
)
from communication.shared.uploads import validate_evidence_content

logger = logging.getLogger(__name__)

ALLOWED_DISPUTE_TRANSITIONS: dict[DisputeStatus, set[DisputeStatus]] = {
    DisputeStatus.SUBMITTED: {
        DisputeStatus.UNDER_REVIEW,
        DisputeStatus.AWAITING_RESPONSE,
        DisputeStatus.RESOLVED,
        DisputeStatus.REJECTED,
    },
    DisputeStatus.UNDER_REVIEW: {
        DisputeStatus.AWAITING_RESPONSE,
        DisputeStatus.RESOLVED,
        DisputeStatus.REJECTED,
    },
    DisputeStatus.AWAITING_RESPONSE: {
        DisputeStatus.UNDER_REVIEW,
        DisputeStatus.RESOLVED,
        DisputeStatus.REJECTED,
    },
    DisputeStatus.RESOLVED: {DisputeStatus.APPEALED},
    DisputeStatus.REJECTED: {DisputeStatus.APPEALED},
    DisputeStatus.APPEALED: {DisputeStatus.RESOLVED, DisputeStatus.REJECTED},
}

ALLOWED_EVIDENCE_MIME: dict[str, tuple[str, str]] = {
    "image/jpeg": ("jpg", "IMAGE"),
    "image/png": ("png", "IMAGE"),
    "image/webp": ("webp", "IMAGE"),
    "application/pdf": ("pdf", "DOCUMENT"),
}


class DisputeService:
    """Manages dispute reporting, private evidence, admin review, verified misconduct, and appeals."""

    def __init__(
        self,
        db: Session,
        storage_port: StoragePort,
        moderation_port: AccountModerationPort,
    ) -> None:
        self.db = db
        self.storage_port = storage_port
        self.moderation_port = moderation_port

    def _load_exchange(self, exchange_id: UUID) -> ExchangeCycle:
        exchange = self.db.scalar(
            select(ExchangeCycle)
            .options(selectinload(ExchangeCycle.participants))
            .where(ExchangeCycle.exchange_id == exchange_id)
        )
        if exchange is None:
            raise NotFoundError(f"Exchange '{exchange_id}' not found.")
        return exchange

    def _load_dispute(self, dispute_id: UUID) -> Dispute:
        dispute = self.db.scalar(
            select(Dispute)
            .options(
                selectinload(Dispute.evidence),
                selectinload(Dispute.responses),
                selectinload(Dispute.misconduct_records),
            )
            .where(Dispute.dispute_id == dispute_id)
            .execution_options(populate_existing=True)
        )
        if dispute is None:
            raise NotFoundError(f"Dispute '{dispute_id}' not found.")
        return dispute

    def _require_exchange_participant(self, exchange: ExchangeCycle, user_id: UUID) -> set[UUID]:
        participant_ids = {p.user_id for p in exchange.participants}
        if user_id not in participant_ids:
            raise UnauthorizedParticipantError(
                "Only participants of this exchange can perform this dispute operation."
            )
        return participant_ids

    def _transition_dispute(self, dispute: Dispute, target: DisputeStatus) -> None:
        current = DisputeStatus(dispute.dispute_status)
        if target not in ALLOWED_DISPUTE_TRANSITIONS.get(current, set()):
            raise InvalidStateTransitionError(
                f"Cannot transition dispute from '{current.value}' to '{target.value}'."
            )
        dispute.dispute_status = target.value
        dispute.updated_at = utc_now()

    def _to_detail(self, dispute: Dispute) -> DisputeDetailResponse:
        evidence_list = []
        for ev in dispute.evidence:
            url = self.storage_port.generate_signed_url(
                bucket=settings.supabase_storage_dispute_bucket,
                storage_path=ev.storage_path,
                expires_in_seconds=300,
            )
            evidence_list.append(
                DisputeEvidenceResponse(
                    evidence_id=ev.evidence_id,
                    dispute_id=ev.dispute_id,
                    submitted_by=ev.submitted_by,
                    storage_path=ev.storage_path,
                    evidence_type=ev.evidence_type,
                    content_type=ev.content_type,
                    size_bytes=ev.size_bytes,
                    description=ev.description,
                    signed_url=url,
                    created_at=ev.created_at,
                )
            )

        return DisputeDetailResponse(
            dispute_id=dispute.dispute_id,
            exchange_id=dispute.exchange_id,
            reporter_id=dispute.reporter_id,
            reported_user_id=dispute.reported_user_id,
            dispute_category=DisputeCategory(dispute.dispute_category),
            description=dispute.description,
            dispute_status=DisputeStatus(dispute.dispute_status),
            admin_decision_reason=dispute.admin_decision_reason,
            decided_by_admin_id=dispute.decided_by_admin_id,
            created_at=dispute.created_at,
            updated_at=dispute.updated_at,
            resolved_at=dispute.resolved_at,
            evidence=evidence_list,
            responses=[
                DisputeParticipantReplyResponse.model_validate(r) for r in dispute.responses
            ],
            misconduct_records=[
                MisconductRecordResponse.model_validate(m) for m in dispute.misconduct_records
            ],
        )

    # --- Participant Operations ---

    def submit_dispute(
        self, payload: SubmitDisputeRequest, actor: CurrentUser
    ) -> DisputeDetailResponse:
        """Create a dispute record without creating any public misconduct warning."""
        exchange = self._load_exchange(payload.exchange_id)
        participant_ids = self._require_exchange_participant(exchange, actor.user_id)

        if payload.reported_user_id is not None:
            if payload.reported_user_id == actor.user_id:
                raise BusinessRuleError("You cannot report yourself in a dispute.")
            if payload.reported_user_id not in participant_ids:
                raise BusinessRuleError("Reported user is not a participant in this exchange.")

        dispute = Dispute(
            exchange_id=payload.exchange_id,
            reporter_id=actor.user_id,
            reported_user_id=payload.reported_user_id,
            dispute_category=payload.dispute_category.value,
            description=payload.description.strip(),
            dispute_status=DisputeStatus.SUBMITTED.value,
        )
        self.db.add(dispute)
        self.db.flush()

        record_exchange_event(
            self.db,
            exchange_id=payload.exchange_id,
            event_type=ExchangeEventType.DISPUTE_SUBMITTED,
            actor_id=actor.user_id,
            metadata={
                "dispute_id": str(dispute.dispute_id),
                "category": payload.dispute_category.value,
            },
            is_private_dispute_event=True,
        )

        other_participants = [uid for uid in participant_ids if uid != actor.user_id]
        notification_dispatcher.notify_users(
            self.db,
            user_ids=other_participants,
            event_type=NotificationEventType.DISPUTE_SUBMITTED,
            content="A dispute has been submitted regarding your exchange. You may submit a response.",
            exchange_id=payload.exchange_id,
            dedup_key_prefix=f"dispute_sub:{dispute.dispute_id}",
        )

        self.db.commit()
        return self._to_detail(self._load_dispute(dispute.dispute_id))

    def get_dispute(self, dispute_id: UUID, actor: CurrentUser) -> DisputeDetailResponse:
        dispute = self._load_dispute(dispute_id)
        if not actor.is_admin:
            exchange = self._load_exchange(dispute.exchange_id)
            self._require_exchange_participant(exchange, actor.user_id)
        return self._to_detail(dispute)

    def upload_evidence(
        self,
        dispute_id: UUID,
        actor: CurrentUser,
        *,
        content: bytes,
        content_type: str,
        description: str | None = None,
    ) -> DisputeEvidenceResponse:
        dispute = self._load_dispute(dispute_id)
        if not actor.is_admin:
            exchange = self._load_exchange(dispute.exchange_id)
            self._require_exchange_participant(exchange, actor.user_id)

        ext, ev_type = validate_evidence_content(
            content, content_type, settings.max_image_size_bytes
        )

        storage_path = f"disputes/{dispute.dispute_id}/{uuid4()}.{ext}"
        try:
            stored = self.storage_port.upload_file(
                bucket=settings.supabase_storage_dispute_bucket,
                storage_path=storage_path,
                content=content,
                content_type=content_type.split(";")[0].strip().lower(),
            )
        except Exception as exc:
            logger.exception("Dispute evidence upload failed for dispute %s", dispute_id)
            raise ExternalServiceError(
                "Failed to upload dispute evidence to secure storage."
            ) from exc

        evidence = DisputeEvidence(
            dispute_id=dispute.dispute_id,
            submitted_by=actor.user_id,
            storage_path=stored.storage_path,
            evidence_type=ev_type,
            content_type=stored.content_type,
            size_bytes=stored.size_bytes,
            description=description.strip() if description else None,
        )
        self.db.add(evidence)
        self.db.commit()

        url = self.storage_port.generate_signed_url(
            bucket=settings.supabase_storage_dispute_bucket,
            storage_path=evidence.storage_path,
            expires_in_seconds=300,
        )
        return DisputeEvidenceResponse(
            evidence_id=evidence.evidence_id,
            dispute_id=evidence.dispute_id,
            submitted_by=evidence.submitted_by,
            storage_path=evidence.storage_path,
            evidence_type=evidence.evidence_type,
            content_type=evidence.content_type,
            size_bytes=evidence.size_bytes,
            description=evidence.description,
            signed_url=url,
            created_at=evidence.created_at,
        )

    def submit_participant_response(
        self,
        dispute_id: UUID,
        payload: SubmitDisputeResponseRequest,
        actor: CurrentUser,
    ) -> DisputeDetailResponse:
        dispute = self._load_dispute(dispute_id)
        exchange = self._load_exchange(dispute.exchange_id)
        participant_ids = self._require_exchange_participant(exchange, actor.user_id)

        if DisputeStatus(dispute.dispute_status) in {
            DisputeStatus.RESOLVED,
            DisputeStatus.REJECTED,
        }:
            raise BusinessRuleError("Cannot submit responses to a closed dispute.")

        reply = DisputeResponse(
            dispute_id=dispute.dispute_id,
            responder_id=actor.user_id,
            response_text=payload.response_text.strip(),
        )
        self.db.add(reply)
        dispute.updated_at = utc_now()

        other_participants = [uid for uid in participant_ids if uid != actor.user_id]
        notification_dispatcher.notify_users(
            self.db,
            user_ids=other_participants,
            event_type=NotificationEventType.DISPUTE_RESPONSE,
            content="A participant submitted a response to your exchange dispute.",
            exchange_id=dispute.exchange_id,
        )

        self.db.commit()
        return self._to_detail(self._load_dispute(dispute.dispute_id))

    # --- Administrator Operations (Protected by require_admin) ---

    def list_all_disputes_admin(self) -> list[DisputeDetailResponse]:
        disputes = self.db.scalars(
            select(Dispute)
            .options(
                selectinload(Dispute.evidence),
                selectinload(Dispute.responses),
                selectinload(Dispute.misconduct_records),
            )
            .order_by(Dispute.created_at.desc())
        ).all()
        return [self._to_detail(d) for d in disputes]

    def update_dispute_status_admin(
        self, dispute_id: UUID, new_status: DisputeStatus
    ) -> DisputeDetailResponse:
        dispute = self._load_dispute(dispute_id)
        if new_status in {DisputeStatus.RESOLVED, DisputeStatus.REJECTED}:
            raise BusinessRuleError(
                "Use the admin-decision endpoint to record a resolution reason and outcome."
            )
        self._transition_dispute(dispute, new_status)
        self.db.commit()
        return self._to_detail(self._load_dispute(dispute.dispute_id))

    def record_admin_decision(
        self,
        dispute_id: UUID,
        payload: AdminDisputeDecisionRequest,
        admin: CurrentUser,
    ) -> DisputeDetailResponse:
        """Record an administrative decision and optionally create a verified misconduct record."""
        dispute = self._load_dispute(dispute_id)
        exchange = self._load_exchange(dispute.exchange_id)
        participant_ids = [p.user_id for p in exchange.participants]

        if payload.outcome_status not in {DisputeStatus.RESOLVED, DisputeStatus.REJECTED}:
            raise BusinessRuleError("Admin decision outcome must be RESOLVED or REJECTED.")

        self._transition_dispute(dispute, payload.outcome_status)
        dispute.admin_decision_reason = payload.decision_reason.strip()
        dispute.decided_by_admin_id = admin.user_id
        dispute.resolved_at = utc_now()

        if payload.verify_misconduct:
            target_user_id = payload.misconduct_user_id or dispute.reported_user_id
            if target_user_id is None:
                raise BusinessRuleError(
                    "misconduct_user_id must be specified when verify_misconduct is true."
                )
            if target_user_id not in set(participant_ids):
                raise BusinessRuleError("Misconduct target user did not participate in this exchange.")

            action = (
                payload.misconduct_action
                if payload.misconduct_action != MisconductAction.NONE
                else MisconductAction.WARNING
            )
            misconduct = MisconductRecord(
                user_id=target_user_id,
                exchange_id=dispute.exchange_id,
                dispute_id=dispute.dispute_id,
                category=dispute.dispute_category,
                verified_reason=payload.decision_reason.strip(),
                action_taken=action.value,
                administrator_id=admin.user_id,
                is_active=True,
            )
            self.db.add(misconduct)
            self.db.flush()

            try:
                mod_result = self.moderation_port.apply_account_restriction(
                    user_id=target_user_id,
                    action=action,
                    reason=payload.decision_reason.strip(),
                    admin_id=admin.user_id,
                    misconduct_id=misconduct.misconduct_id,
                )
            except Exception as exc:
                self.db.rollback()
                raise ExternalServiceError(
                    f"Member 2 moderation service error while recording misconduct: {exc}"
                ) from exc

            if not mod_result.success:
                self.db.rollback()
                raise ExternalServiceError(
                    f"Member 2 moderation service rejected account action: {mod_result.message}"
                )

            misconduct.moderation_audit_ref = mod_result.audit_reference_id

            notification_dispatcher.send(
                self.db,
                user_id=target_user_id,
                event_type=NotificationEventType.MISCONDUCT_WARNING,
                content=(
                    f"An administrator verified exchange misconduct ({action.value}): "
                    f"{payload.decision_reason.strip()}. You may submit an appeal."
                ),
                exchange_id=dispute.exchange_id,
                dedup_key=f"misconduct:{misconduct.misconduct_id}",
            )

        record_exchange_event(
            self.db,
            exchange_id=dispute.exchange_id,
            event_type=ExchangeEventType.DISPUTE_RESOLVED,
            actor_id=admin.user_id,
            metadata={
                "dispute_id": str(dispute.dispute_id),
                "outcome": payload.outcome_status.value,
                "verified_misconduct": payload.verify_misconduct,
            },
            is_private_dispute_event=True,
        )

        notification_dispatcher.notify_users(
            self.db,
            user_ids=participant_ids,
            event_type=NotificationEventType.ADMINISTRATIVE_DECISION,
            content=f"An administrative decision ({payload.outcome_status.value}) has been recorded for your dispute.",
            exchange_id=dispute.exchange_id,
        )

        self.db.commit()
        return self._to_detail(self._load_dispute(dispute.dispute_id))

    # --- Appeals ---

    def submit_appeal(
        self,
        misconduct_id: UUID,
        payload: SubmitAppealRequest,
        actor: CurrentUser,
    ) -> UserAppealResponse:
        misconduct = self.db.scalar(
            select(MisconductRecord).where(MisconductRecord.misconduct_id == misconduct_id)
        )
        if misconduct is None:
            raise NotFoundError(f"Misconduct record '{misconduct_id}' not found.")
        if misconduct.user_id != actor.user_id:
            raise ForbiddenError("Only the affected user can appeal this misconduct record.")
        if not misconduct.is_active:
            raise BusinessRuleError(
                "Cannot appeal a misconduct record that is no longer active."
            )

        existing_open = self.db.scalar(
            select(UserAppeal).where(
                UserAppeal.misconduct_id == misconduct_id,
                UserAppeal.appeal_status.in_(
                    [AppealStatus.SUBMITTED.value, AppealStatus.UNDER_REVIEW.value]
                ),
            )
        )
        if existing_open is not None:
            raise ConflictError("An active appeal is already open for this misconduct record.")

        dispute = self._load_dispute(misconduct.dispute_id)
        if DisputeStatus(dispute.dispute_status) != DisputeStatus.APPEALED:
            self._transition_dispute(dispute, DisputeStatus.APPEALED)

        appeal = UserAppeal(
            misconduct_id=misconduct.misconduct_id,
            dispute_id=misconduct.dispute_id,
            user_id=actor.user_id,
            explanation=payload.explanation.strip(),
            appeal_status=AppealStatus.SUBMITTED.value,
        )
        self.db.add(appeal)
        self.db.commit()
        return UserAppealResponse.model_validate(appeal)

    def resolve_appeal(
        self,
        appeal_id: UUID,
        payload: ResolveAppealRequest,
        admin: CurrentUser,
    ) -> UserAppealResponse:
        appeal = self.db.scalar(select(UserAppeal).where(UserAppeal.appeal_id == appeal_id))
        if appeal is None:
            raise NotFoundError(f"Appeal '{appeal_id}' not found.")

        if AppealStatus(appeal.appeal_status) not in {
            AppealStatus.SUBMITTED,
            AppealStatus.UNDER_REVIEW,
        }:
            raise InvalidStateTransitionError(
                f"Appeal '{appeal_id}' is already closed with status '{appeal.appeal_status}'."
            )

        if payload.appeal_status not in {
            AppealStatus.UPHELD,
            AppealStatus.OVERTURNED,
            AppealStatus.REJECTED,
        }:
            raise BusinessRuleError("Appeal resolution must be UPHELD, OVERTURNED, or REJECTED.")

        misconduct = self.db.scalar(
            select(MisconductRecord).where(MisconductRecord.misconduct_id == appeal.misconduct_id)
        )
        dispute = self._load_dispute(appeal.dispute_id)

        if payload.appeal_status == AppealStatus.OVERTURNED and misconduct is not None:
            try:
                mod_result = self.moderation_port.apply_account_restriction(
                    user_id=misconduct.user_id,
                    action=MisconductAction.NONE,
                    reason=f"Appeal overturned: {payload.resolution_reason.strip()}",
                    admin_id=admin.user_id,
                    misconduct_id=misconduct.misconduct_id,
                )
            except Exception as exc:
                self.db.rollback()
                raise ExternalServiceError(
                    f"Member 2 moderation service error while lifting restriction: {exc}"
                ) from exc

            if not mod_result.success:
                self.db.rollback()
                raise ExternalServiceError(
                    f"Could not overturn misconduct because Member 2 moderation failed: {mod_result.message}"
                )
            misconduct.is_active = False

        appeal.appeal_status = payload.appeal_status.value
        appeal.reviewed_by = admin.user_id
        appeal.resolution_reason = payload.resolution_reason.strip()
        appeal.resolved_at = utc_now()

        if DisputeStatus(dispute.dispute_status) == DisputeStatus.APPEALED:
            self._transition_dispute(dispute, DisputeStatus.RESOLVED)

        notification_dispatcher.send(
            self.db,
            user_id=appeal.user_id,
            event_type=NotificationEventType.APPEAL_STATUS_UPDATE,
            content=f"Your misconduct appeal status has been updated to {payload.appeal_status.value}.",
            exchange_id=dispute.exchange_id,
            dedup_key=f"appeal_resolved:{appeal.appeal_id}",
        )

        self.db.commit()
        return UserAppealResponse.model_validate(appeal)

    # --- Public Verified Misconduct Profile Summary ---

    def get_public_misconduct_summary(self, user_id: UUID) -> PublicMisconductSummaryResponse:
        """Return ONLY active, admin-verified misconduct records without internal admin/dispute IDs."""
        records = self.db.scalars(
            select(MisconductRecord)
            .where(
                MisconductRecord.user_id == user_id,
                MisconductRecord.is_active.is_(True),
            )
            .order_by(MisconductRecord.created_at.desc())
        ).all()

        if not records:
            flag = "No verified misconduct"
        else:
            actions = {MisconductAction(r.action_taken) for r in records}
            if (
                MisconductAction.PERMANENT_RESTRICTION in actions
                or MisconductAction.TEMPORARY_RESTRICTION in actions
            ):
                flag = "Account restricted"
            elif MisconductAction.WARNING in actions:
                flag = "Warning issued"
            else:
                flag = "Verified exchange misconduct"

        return PublicMisconductSummaryResponse(
            user_id=user_id,
            profile_flag=flag,
            active_verified_misconduct_count=len(records),
            verified_records=[PublicMisconductRecordResponse.model_validate(r) for r in records],
        )

