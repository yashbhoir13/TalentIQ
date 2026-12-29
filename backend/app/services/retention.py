from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.models import AttendanceRecord, AuditLog, Candidate, IngestionLog


def apply_retention_policies(db: Session, organization_id: str) -> dict[str, int]:
    """Enforce configured retention periods per organization.
    Anonymizes expired candidate PII and purges expired operational logs.
    """
    settings = get_settings()
    now = datetime.now(timezone.utc)

    audit_cutoff = now - timedelta(days=settings.retention_audit_logs_days)
    ingestion_cutoff = now - timedelta(days=settings.retention_ingestion_logs_days)
    attendance_cutoff = (now - timedelta(days=settings.retention_attendance_days)).date()
    candidate_cutoff = now - timedelta(days=settings.retention_candidate_pii_days)

    deleted_audit = (
        db.query(AuditLog)
        .filter(
            AuditLog.organization_id == organization_id,
            AuditLog.created_at < audit_cutoff,
        )
        .delete(synchronize_session=False)
    )
    deleted_ingestion = (
        db.query(IngestionLog)
        .filter(
            IngestionLog.organization_id == organization_id,
            IngestionLog.started_at < ingestion_cutoff,
        )
        .delete(synchronize_session=False)
    )
    deleted_attendance = (
        db.query(AttendanceRecord)
        .filter(
            AttendanceRecord.organization_id == organization_id,
            AttendanceRecord.attendance_date < attendance_cutoff,
        )
        .delete(synchronize_session=False)
    )
    anonymized_candidates = (
        db.query(Candidate)
        .filter(
            Candidate.organization_id == organization_id,
            Candidate.created_at < candidate_cutoff,
            Candidate.email_masked.is_not(None),
        )
        .update(
            {Candidate.email_masked: None, Candidate.email_hash: None},
            synchronize_session=False,
        )
    )
    db.commit()
    return {
        "deleted_audit_logs": deleted_audit,
        "deleted_ingestion_logs": deleted_ingestion,
        "deleted_attendance_records": deleted_attendance,
        "anonymized_candidates": anonymized_candidates,
    }
