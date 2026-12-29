from __future__ import annotations

from typing import Union

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.deps import CurrentUser, get_event_collector_org, require_permission
from backend.app.database.session import get_db
from backend.app.models import Organization, WorkforceEvent
from backend.app.services.event_collector import (
    SUPPORTED_EVENT_TYPES,
    WorkforceEventIn,
    ingest_workforce_event,
)

router = APIRouter(prefix="/workforce/events", tags=["Custom HR Event Collector"])


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def collect_workforce_events(
    payload: Union[WorkforceEventIn, list[WorkforceEventIn]],
    org: Organization = Depends(get_event_collector_org),
    db: Session = Depends(get_db),
):
    """Ingest one or more validated, idempotent HR lifecycle events from an authorized system."""
    settings = get_settings()
    events = payload if isinstance(payload, list) else [payload]
    if len(events) > settings.event_collector_max_batch:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Batch exceeds max allowed size ({settings.event_collector_max_batch}).",
        )

    results = []
    processed = 0
    duplicates = 0
    failed = 0
    for ev in events:
        try:
            res = ingest_workforce_event(db, organization_id=org.id, event=ev)
            if res["status"] == "processed":
                processed += 1
            elif res["status"] == "duplicate_ignored":
                duplicates += 1
            results.append(res)
        except ValueError as exc:
            failed += 1
            results.append({"status": "failed", "error": str(exc), "event_type": ev.event_type})

    return {
        "organization_id": org.id,
        "received": len(events),
        "processed": processed,
        "duplicates_ignored": duplicates,
        "failed": failed,
        "results": results,
    }


@router.get("")
def list_workforce_events(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: CurrentUser = Depends(require_permission("read_analytics")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(WorkforceEvent)
        .filter(WorkforceEvent.organization_id == current_user.organization_id)
        .order_by(WorkforceEvent.ingested_at.desc())
        .limit(limit)
        .all()
    )
    return {
        "supported_event_types": list(SUPPORTED_EVENT_TYPES),
        "events": [
            {
                "id": r.id,
                "event_type": r.event_type,
                "source_system": r.source_system,
                "idempotency_key": r.idempotency_key,
                "employee_external_id": r.employee_external_id,
                "event_timestamp": r.event_timestamp.isoformat(),
                "ingested_at": r.ingested_at.isoformat(),
                "processing_status": r.processing_status,
                "error_message": r.error_message,
            }
            for r in rows
        ],
    }
