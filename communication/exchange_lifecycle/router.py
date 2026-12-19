"""FastAPI router for Module A – Exchange Lifecycle Management."""

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from communication.contracts.mocks import (
    get_item_eligibility_port,
    get_ownership_transfer_port,
    get_reservation_port,
)
from communication.contracts.ports import (
    ItemEligibilityPort,
    OwnershipTransferPort,
    ReservationPort,
)
from communication.exchange_lifecycle.schemas import (
    CancelExchangeRequest,
    CreateProposalRequest,
    ExchangeDetailResponse,
    ExpiryEventRequest,
    HandoverFailureRequest,
    RejectProposalRequest,
)
from communication.exchange_lifecycle.service import ExchangeLifecycleService
from communication.integrations.member3_bridge import (
    CreateProposalFromMatchRequest,
    convert_member3_cycle_to_proposal,
)
from communication.shared.auth import CurrentUser, get_active_user, require_admin
from communication.shared.database import get_db

router = APIRouter(prefix="/api/v1/exchanges", tags=["Exchange Lifecycle"])


def get_exchange_service(
    db: Session = Depends(get_db),
    reservation_port: ReservationPort = Depends(get_reservation_port),
    ownership_port: OwnershipTransferPort = Depends(get_ownership_transfer_port),
    item_eligibility_port: ItemEligibilityPort = Depends(get_item_eligibility_port),
) -> ExchangeLifecycleService:
    return ExchangeLifecycleService(
        db=db,
        reservation_port=reservation_port,
        ownership_port=ownership_port,
        item_eligibility_port=item_eligibility_port,
    )


@router.post(
    "/proposals",
    response_model=ExchangeDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_exchange_proposal(
    payload: CreateProposalRequest,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Create a new exchange proposal from Member 3's finalized candidate cycle."""
    exchange = service.create_proposal(payload, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post(
    "/proposals/from-match",
    response_model=ExchangeDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_exchange_proposal_from_member3_match(
    payload: CreateProposalFromMatchRequest,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Convert Member 3's CandidateCycleOut (hops) directly into a validated Member 4 proposal."""
    converted = convert_member3_cycle_to_proposal(payload)
    exchange = service.create_proposal(converted, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)


@router.get("", response_model=list[ExchangeDetailResponse])
def list_my_exchanges(
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> list[ExchangeDetailResponse]:
    """List exchanges the authenticated user participates in (or all for admins)."""
    exchanges = service.list_exchanges_for_user(actor=current_user)
    return [ExchangeDetailResponse.model_validate(ex) for ex in exchanges]


@router.get("/{exchange_id}", response_model=ExchangeDetailResponse)
def get_exchange_detail(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Retrieve a single exchange (restricted to its participants or administrators)."""
    exchange = service.get_exchange(exchange_id, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/open", response_model=ExchangeDetailResponse)
def open_exchange_proposal(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Transition a PROPOSED exchange to AWAITING_ACCEPTANCE."""
    exchange = service.open_proposal(exchange_id, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/accept", response_model=ExchangeDetailResponse)
def accept_exchange_proposal(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Record participant acceptance. Advances once all participants accept."""
    exchange = service.accept_proposal(exchange_id, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/reject", response_model=ExchangeDetailResponse)
def reject_exchange_proposal(
    exchange_id: UUID,
    payload: RejectProposalRequest,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Record participant rejection and cancel the proposal."""
    exchange = service.reject_proposal(exchange_id, actor=current_user, reason=payload.reason)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/confirm-availability", response_model=ExchangeDetailResponse)
def confirm_item_availability(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Owner manually confirms availability of their offered item."""
    exchange = service.confirm_owner_availability(exchange_id, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/retry-reservation", response_model=ExchangeDetailResponse)
def retry_exchange_reservation(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Safely retry Member 2 reservation after a deterministic failure once all owners confirmed."""
    exchange = service.retry_reservation(exchange_id, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/cancel", response_model=ExchangeDetailResponse)
def cancel_exchange(
    exchange_id: UUID,
    payload: CancelExchangeRequest,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Cancel an exchange safely (holds reservations & disputes if handover already started)."""
    exchange = service.cancel_exchange(exchange_id, actor=current_user, reason=payload.reason)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/expire", response_model=ExchangeDetailResponse)
def expire_exchange(
    exchange_id: UUID,
    payload: ExpiryEventRequest,
    admin_user: CurrentUser = Depends(require_admin),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Process a reservation/proposal expiry event triggered by Member 2."""
    exchange = service.handle_expiry_event(exchange_id, actor=admin_user, reason=payload.reason)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/initiate-handover", response_model=ExchangeDetailResponse)
def initiate_handover(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Move a READY_FOR_HANDOVER exchange into HANDOVER_IN_PROGRESS."""
    exchange = service.initiate_handover(exchange_id, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/confirm-handover", response_model=ExchangeDetailResponse)
def confirm_handover(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Confirm that the authenticated participant handed over their offered item."""
    exchange = service.confirm_handover(exchange_id, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/confirm-receipt", response_model=ExchangeDetailResponse)
def confirm_receipt(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Confirm that the authenticated participant received their expected item."""
    exchange = service.confirm_receipt(exchange_id, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/report-handover-failure", response_model=ExchangeDetailResponse)
def report_handover_failure(
    exchange_id: UUID,
    payload: HandoverFailureRequest,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Report a partial handover or failed receipt; transitions to DISPUTED and holds reservations."""
    exchange = service.report_handover_failure(
        exchange_id, actor=current_user, reason=payload.reason
    )
    return ExchangeDetailResponse.model_validate(exchange)


@router.post("/{exchange_id}/complete", response_model=ExchangeDetailResponse)
def complete_exchange(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ExchangeLifecycleService = Depends(get_exchange_service),
) -> ExchangeDetailResponse:
    """Validate all handover & receipt confirmations, trigger ownership transfer, and complete."""
    exchange = service.complete_exchange(exchange_id, actor=current_user)
    return ExchangeDetailResponse.model_validate(exchange)

