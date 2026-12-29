from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class Shift(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "shifts"
    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_shifts_org_code"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[Optional[str]] = mapped_column(String(120), index=True)
    source_system: Mapped[str] = mapped_column(String(64), default="manual", nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    start_time: Mapped[Optional[str]] = mapped_column(String(16))  # HH:MM
    end_time: Mapped[Optional[str]] = mapped_column(String(16))
    expected_hours: Mapped[float] = mapped_column(Float, default=8.0, nullable=False)
    grace_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)


class Employee(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "employee_code", name="uq_employees_org_code"
        ),
        Index("ix_employees_org_status", "organization_id", "employment_status"),
        Index("ix_employees_org_dept", "organization_id", "department_id"),
        Index("ix_employees_org_loc", "organization_id", "location_id"),
        Index("ix_employees_external", "organization_id", "source_system", "external_id"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[Optional[str]] = mapped_column(String(120))
    source_system: Mapped[str] = mapped_column(String(64), default="zoho_people", nullable=False)
    employee_code: Mapped[str] = mapped_column(String(80), nullable=False)
    pseudonym_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)

    # PII fields are encrypted or restricted to authorized HR roles only
    full_name_encrypted: Mapped[Optional[str]] = mapped_column(Text)
    email_masked: Mapped[Optional[str]] = mapped_column(String(255))

    department_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("departments.id", ondelete="SET NULL")
    )
    location_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("locations.id", ondelete="SET NULL")
    )
    shift_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("shifts.id", ondelete="SET NULL")
    )

    job_role: Mapped[Optional[str]] = mapped_column(String(160), index=True)
    job_level: Mapped[Optional[str]] = mapped_column(String(64))
    employment_type: Mapped[str] = mapped_column(
        String(64), default="full_time", nullable=False, index=True
    )
    employment_status: Mapped[str] = mapped_column(
        String(64), default="active", nullable=False, index=True
    )  # active, inactive, on_leave, exited
    hire_date: Mapped[Optional[date]] = mapped_column(Date, index=True)
    exit_date: Mapped[Optional[date]] = mapped_column(Date, index=True)
    manager_employee_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("employees.id", ondelete="SET NULL")
    )
    recruitment_source: Mapped[Optional[str]] = mapped_column(String(120), index=True)

    # Compensation populated ONLY when payroll authorization is enabled
    compensation_band: Mapped[Optional[str]] = mapped_column(String(64))
    annual_cost_encrypted: Mapped[Optional[str]] = mapped_column(Text)
    annual_cost_amount: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    cost_currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)

    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class EmploymentHistory(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "employment_history"
    __table_args__ = (
        Index("ix_emp_history_emp_eff", "organization_id", "employee_id", "effective_date"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    change_type: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # hired, transfer, promotion, status_change, exited
    previous_department_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("departments.id", ondelete="SET NULL")
    )
    new_department_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("departments.id", ondelete="SET NULL")
    )
    previous_job_role: Mapped[Optional[str]] = mapped_column(String(160))
    new_job_role: Mapped[Optional[str]] = mapped_column(String(160))
    previous_status: Mapped[Optional[str]] = mapped_column(String(64))
    new_status: Mapped[Optional[str]] = mapped_column(String(64))
    effective_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    source_system: Mapped[str] = mapped_column(String(64), default="zoho_people", nullable=False)


class AttendanceRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "employee_id", "attendance_date", name="uq_attendance_org_emp_date"
        ),
        Index("ix_attendance_org_date", "organization_id", "attendance_date"),
        Index("ix_attendance_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    shift_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("shifts.id", ondelete="SET NULL")
    )
    external_id: Mapped[Optional[str]] = mapped_column(String(120))
    source_system: Mapped[str] = mapped_column(String(64), default="zoho_people", nullable=False)
    attendance_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # present, absent, on_leave, holiday, weekend, half_day
    check_in_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    check_out_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    hours_worked: Mapped[Optional[float]] = mapped_column(Float)
    late_minutes: Mapped[Optional[int]] = mapped_column(Integer)
    is_late: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class LeaveRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "leave_records"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "source_system", "external_id", name="uq_leave_org_src_ext"
        ),
        Index("ix_leave_org_dates", "organization_id", "start_date", "end_date"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    source_system: Mapped[str] = mapped_column(String(64), default="zoho_people", nullable=False)
    leave_type: Mapped[str] = mapped_column(String(80), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    duration_days: Mapped[float] = mapped_column(Float, nullable=False)
    approval_status: Mapped[str] = mapped_column(
        String(32), default="approved", nullable=False
    )  # approved, pending, rejected, cancelled


class ExitRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "exit_records"
    __table_args__ = (
        UniqueConstraint("organization_id", "employee_id", "exit_date", name="uq_exit_org_emp_date"),
        Index("ix_exit_org_date", "organization_id", "exit_date"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    exit_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    exit_type: Mapped[str] = mapped_column(
        String(32), default="unknown", nullable=False
    )  # voluntary, involuntary, retirement, contract_end, unknown
    reason_category: Mapped[Optional[str]] = mapped_column(String(120))
    department_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("departments.id", ondelete="SET NULL")
    )
    location_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("locations.id", ondelete="SET NULL")
    )
    tenure_months: Mapped[Optional[float]] = mapped_column(Float)
    source_system: Mapped[str] = mapped_column(String(64), default="zoho_people", nullable=False)


class TrainingProgram(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "training_programs"
    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_training_prog_org_code"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(120), default="general", nullable=False)
    skill_domain: Mapped[Optional[str]] = mapped_column(String(120))
    duration_hours: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    provider: Mapped[Optional[str]] = mapped_column(String(120))


class TrainingParticipation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "training_participation"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "employee_id",
            "program_id",
            "enrolled_date",
            name="uq_training_part_org_emp_prog_date",
        ),
        Index("ix_training_part_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    program_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("training_programs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    enrolled_date: Mapped[date] = mapped_column(Date, nullable=False)
    completed_date: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        String(32), default="enrolled", nullable=False
    )  # enrolled, in_progress, completed, dropped
    hours_completed: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    score: Mapped[Optional[float]] = mapped_column(Float)
    source_system: Mapped[str] = mapped_column(String(64), default="event_collector", nullable=False)


class WorkforceEvent(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "workforce_events"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "source_system", "idempotency_key", name="uq_events_org_src_idem"
        ),
        Index("ix_events_org_type_ts", "organization_id", "event_type", "event_timestamp"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    source_system: Mapped[str] = mapped_column(String(80), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    employee_external_id: Mapped[Optional[str]] = mapped_column(String(120), index=True)
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    processing_status: Mapped[str] = mapped_column(
        String(32), default="processed", nullable=False
    )  # accepted, processed, failed, ignored
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
