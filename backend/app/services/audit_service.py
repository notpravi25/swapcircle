from typing import Any

from sqlalchemy.orm import Session

from app.models.admin import AdminAuditLog


def write_audit_log(
    db: Session,
    *,
    administrator_id: str,
    action_type: str,
    affected_entity_type: str,
    affected_entity_id: str,
    reason: str,
    previous_value: dict[str, Any] | None = None,
    updated_value: dict[str, Any] | None = None,
) -> AdminAuditLog:
    """Append an immutable admin audit log entry inside the caller's active transaction."""
    entry = AdminAuditLog(
        administrator_id=administrator_id,
        action_type=action_type,
        affected_entity_type=affected_entity_type,
        affected_entity_id=affected_entity_id,
        reason=reason.strip(),
        previous_value=previous_value,
        updated_value=updated_value,
    )
    db.add(entry)
    return entry

