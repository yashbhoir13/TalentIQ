from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class JobPosition(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "job_positions"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "source_system", "external_id", name="uq_jobs_org_src_ext"
        ),
        Index("ix_jobs_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    source_system: Mapped[str] = mapped_column(String(64), default="greenhouse_v3", nullable=False)
    requisition_code: Mapped[Optional[str]] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    department_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("departments.id", ondelete="SET NULL")
    )
    location_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("locations.id", ondelete="SET NULL")
    )
    employment_type: Mapped[str] = mapped_column(String(64), default="full_time", nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="open", nullable=False
    )  # open, closed, draft, on_hold
    headcount_target: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    opened_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class Candidate(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Minimized candidate entity: avoids storing unnecessary PII."""

    __tablename__ = "candidates"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "source_system", "external_id", name="uq_cand_org_src_ext"
        ),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    source_system: Mapped[str] = mapped_column(String(64), default="greenhouse_v3", nullable=False)
    pseudonym_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    email_hash: Mapped[Optional[str]] = mapped_column(String(128))
    email_masked: Mapped[Optional[str]] = mapped_column(String(255))
    primary_source: Mapped[Optional[str]] = mapped_column(String(120), index=True)
    created_external_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class Application(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "source_system", "external_id", name="uq_app_org_src_ext"
        ),
        Index("ix_app_org_status", "organization_id", "status"),
        Index("ix_app_org_job", "organization_id", "job_position_id"),
        Index("ix_app_org_source", "organization_id", "recruitment_source"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    source_system: Mapped[str] = mapped_column(String(64), default="greenhouse_v3", nullable=False)
    job_position_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("job_positions.id", ondelete="SET NULL")
    )
    candidate_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("candidates.id", ondelete="SET NULL")
    )
    current_stage_name: Mapped[str] = mapped_column(String(120), default="Application", nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="active", nullable=False
    )  # active, hired, rejected, withdrawn
    recruitment_source: Mapped[str] = mapped_column(String(120), default="unknown", nullable=False)
    rejection_reason: Mapped[Optional[str]] = mapped_column(String(200))
    applied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True)
    hired_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    rejected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class RecruitmentStage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "recruitment_stages"
    __table_args__ = (
        Index("ix_rec_stages_org_app", "organization_id", "application_id"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_stage_id: Mapped[Optional[str]] = mapped_column(String(120))
    stage_name: Mapped[str] = mapped_column(String(120), nullable=False)
    stage_category: Mapped[str] = mapped_column(
        String(64), default="screening", nullable=False
    )  # application, screening, interview, offer, hired
    stage_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    entered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    exited_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_days: Mapped[Optional[float]] = mapped_column(Float)


class Interview(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "interviews"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "source_system", "external_id", name="uq_interview_org_src_ext"
        ),
        Index("ix_interviews_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    source_system: Mapped[str] = mapped_column(String(64), default="greenhouse_v3", nullable=False)
    interview_type: Mapped[str] = mapped_column(String(120), default="interview", nullable=False)
    status: Mapped[str] = mapped_column(
        String(64), default="scheduled", nullable=False
    )  # scheduled, awaiting_feedback, complete, cancelled
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class Offer(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "offers"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "source_system", "external_id", name="uq_offer_org_src_ext"
        ),
        Index("ix_offers_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    source_system: Mapped[str] = mapped_column(String(64), default="greenhouse_v3", nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="pending", nullable=False
    )  # pending, accepted, rejected, rescinded, deprecated
    offered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    target_start_date: Mapped[Optional[date]] = mapped_column(Date)
    compensation_amount_encrypted: Mapped[Optional[str]] = mapped_column(Text)
    currency: Mapped[Optional[str]] = mapped_column(String(8))
