from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.app.core.security import sanitize_payload
from backend.app.models import AuditLog


def record_audit_log(
    db: Session,
    *,
    organization_id: Optional[str],
    actor_user_id: Optional[str],
    actor_role: Optional[str],
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    status: str = "success",
    ip_address: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
) -> AuditLog:
    entry = AuditLog(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        status=status,
        ip_address=ip_address,
        details_json=sanitize_payload(details) if details else None,
    )
    db.add(entry)
    db.commit()
    return entry
