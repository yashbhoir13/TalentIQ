from __future__ import annotations

import hashlib
from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from backend.app.core.security import pseudonymize_identifier
from backend.app.database.base import utcnow
from backend.app.models import (
    AttendanceRecord,
    Department,
    Employee,
    EmploymentHistory,
    ExitRecord,
    LeaveRecord,
    TrainingParticipation,
    TrainingProgram,
    WorkforceEvent,
)

SUPPORTED_EVENT_TYPES = (
    "employee_onboarding_completed",
    "training_completed",
    "attendance_recorded",
    "leave_approved",
    "department_changed",
    "employee_status_changed",
    "exit_process_completed",
)


class WorkforceEventIn(BaseModel):
    event_id: Optional[str] = Field(
        default=None,
        description="Unique event ID from source HR system used for idempotent deduplication.",
    )
    event_type: Literal[
        "employee_onboarding_completed",
        "training_completed",
        "attendance_recorded",
        "leave_approved",
        "department_changed",
        "employee_status_changed",
        "exit_process_completed",
    ]
    source_system: str = Field(min_length=2, max_length=80)
    event_timestamp: datetime
    employee_external_id: str = Field(min_length=1, max_length=120)
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("source_system")
    @classmethod
    def _clean_source(cls, v: str) -> str:
        return v.strip().lower()


def _compute_idempotency_key(event: WorkforceEventIn) -> str:
    if event.event_id and event.event_id.strip():
        return event.event_id.strip()
    canonical = (
        f"{event.source_system}|{event.event_type}|{event.employee_external_id}|"
        f"{event.event_timestamp.isoformat()}|{sorted(event.payload.items())}"
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _parse_iso_date(val: Any, fallback: date) -> date:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if val:
        try:
            return date.fromisoformat(str(val)[:10])
        except ValueError:
            pass
    return fallback


def _ensure_department(db: Session, org_id: str, name: str, source: str) -> Department:
    code = name.strip().upper().replace(" ", "_")[:60]
    dept = (
        db.query(Department)
        .filter(Department.organization_id == org_id, Department.code == code)
        .first()
    )
    if not dept:
        dept = Department(
            organization_id=org_id,
            source_system=source,
            code=code,
            name=name.strip(),
        )
        db.add(dept)
        db.flush()
    return dept


def _get_or_create_employee(
    db: Session, org_id: str, external_id: str, source: str, payload: dict[str, Any]
) -> Employee:
    emp = (
        db.query(Employee)
        .filter(
            Employee.organization_id == org_id,
            Employee.employee_code == external_id,
        )
        .first()
    )
    if not emp:
        emp = Employee(
            organization_id=org_id,
            external_id=external_id,
            employee_code=external_id,
            source_system=source,
            pseudonym_id=pseudonymize_identifier(external_id, org_id),
            employment_status="active",
        )
        if payload.get("department"):
            dept = _ensure_department(db, org_id, str(payload["department"]), source)
            emp.department_id = dept.id
        if payload.get("job_role"):
            emp.job_role = str(payload["job_role"])
        db.add(emp)
        db.flush()
    return emp


def ingest_workforce_event(
    db: Session, *, organization_id: str, event: WorkforceEventIn
) -> dict[str, Any]:
    """Validate, deduplicate, persist, and project a custom HR event into normalized tables."""
    idem_key = _compute_idempotency_key(event)
    existing = (
        db.query(WorkforceEvent)
        .filter(
            WorkforceEvent.organization_id == organization_id,
            WorkforceEvent.source_system == event.source_system,
            WorkforceEvent.idempotency_key == idem_key,
        )
        .first()
    )
    if existing:
        return {
            "status": "duplicate_ignored",
            "idempotency_key": idem_key,
            "event_record_id": existing.id,
        }

    event_row = WorkforceEvent(
        organization_id=organization_id,
        idempotency_key=idem_key,
        source_system=event.source_system,
        event_type=event.event_type,
        employee_external_id=event.employee_external_id,
        event_timestamp=event.event_timestamp,
        ingested_at=utcnow(),
        processing_status="accepted",
        payload_json=event.payload,
    )
    db.add(event_row)
    db.flush()

    ev_date = event.event_timestamp.date()
    emp = _get_or_create_employee(
        db, organization_id, event.employee_external_id, event.source_system, event.payload
    )

    try:
        if event.event_type == "employee_onboarding_completed":
            emp.employment_status = "active"
            emp.hire_date = _parse_iso_date(event.payload.get("hire_date"), ev_date)
            if event.payload.get("job_role"):
                emp.job_role = str(event.payload["job_role"])
            if event.payload.get("employment_type"):
                emp.employment_type = str(event.payload["employment_type"]).lower()
            if event.payload.get("department"):
                dept = _ensure_department(db, organization_id, str(event.payload["department"]), event.source_system)
                emp.department_id = dept.id
            db.add(
                EmploymentHistory(
                    organization_id=organization_id,
                    employee_id=emp.id,
                    change_type="hired",
                    new_department_id=emp.department_id,
                    new_job_role=emp.job_role,
                    new_status="active",
                    effective_date=emp.hire_date,
                    source_system=event.source_system,
                )
            )

        elif event.event_type == "department_changed":
            new_dept_name = str(event.payload.get("new_department") or event.payload.get("department") or "").strip()
            if not new_dept_name:
                raise ValueError("department_changed requires payload.new_department")
            prev_dept_id = emp.department_id
            new_dept = _ensure_department(db, organization_id, new_dept_name, event.source_system)
            emp.department_id = new_dept.id
            db.add(
                EmploymentHistory(
                    organization_id=organization_id,
                    employee_id=emp.id,
                    change_type="transfer",
                    previous_department_id=prev_dept_id,
                    new_department_id=new_dept.id,
                    effective_date=_parse_iso_date(event.payload.get("effective_date"), ev_date),
                    source_system=event.source_system,
                )
            )

        elif event.event_type == "employee_status_changed":
            new_status = str(event.payload.get("new_status") or "").strip().lower()
            if new_status not in {"active", "inactive", "on_leave", "exited"}:
                raise ValueError("employee_status_changed requires valid payload.new_status")
            prev_status = emp.employment_status
            emp.employment_status = new_status
            db.add(
                EmploymentHistory(
                    organization_id=organization_id,
                    employee_id=emp.id,
                    change_type="status_change",
                    previous_status=prev_status,
                    new_status=new_status,
                    effective_date=_parse_iso_date(event.payload.get("effective_date"), ev_date),
                    source_system=event.source_system,
                )
            )

        elif event.event_type == "attendance_recorded":
            att_date = _parse_iso_date(event.payload.get("attendance_date"), ev_date)
            att_status = str(event.payload.get("status") or "present").lower()
            if att_status not in {"present", "absent", "on_leave", "holiday", "weekend", "half_day"}:
                raise ValueError("attendance_recorded received invalid status.")
            hours = event.payload.get("hours_worked")
            late_minutes = event.payload.get("late_minutes")
            existing_att = (
                db.query(AttendanceRecord)
                .filter(
                    AttendanceRecord.organization_id == organization_id,
                    AttendanceRecord.employee_id == emp.id,
                    AttendanceRecord.attendance_date == att_date,
                )
                .first()
            )
            if not existing_att:
                db.add(
                    AttendanceRecord(
                        organization_id=organization_id,
                        employee_id=emp.id,
                        shift_id=emp.shift_id,
                        source_system=event.source_system,
                        attendance_date=att_date,
                        status=att_status,
                        hours_worked=float(hours) if hours is not None else None,
                        late_minutes=int(late_minutes) if late_minutes is not None else None,
                        is_late=bool(late_minutes and int(late_minutes) > 0),
                    )
                )
            else:
                existing_att.status = att_status
                existing_att.hours_worked = float(hours) if hours is not None else existing_att.hours_worked
                existing_att.late_minutes = int(late_minutes) if late_minutes is not None else existing_att.late_minutes
                existing_att.is_late = bool(existing_att.late_minutes and existing_att.late_minutes > 0)

        elif event.event_type == "leave_approved":
            s_date = _parse_iso_date(event.payload.get("start_date"), ev_date)
            e_date = _parse_iso_date(event.payload.get("end_date"), s_date)
            duration = float(event.payload.get("duration_days") or max((e_date - s_date).days + 1, 1))
            ext_id = str(event.payload.get("leave_id") or idem_key)
            existing_leave = (
                db.query(LeaveRecord)
                .filter(
                    LeaveRecord.organization_id == organization_id,
                    LeaveRecord.source_system == event.source_system,
                    LeaveRecord.external_id == ext_id,
                )
                .first()
            )
            if not existing_leave:
                db.add(
                    LeaveRecord(
                        organization_id=organization_id,
                        employee_id=emp.id,
                        external_id=ext_id,
                        source_system=event.source_system,
                        leave_type=str(event.payload.get("leave_type") or "General Leave"),
                        start_date=s_date,
                        end_date=e_date,
                        duration_days=duration,
                        approval_status="approved",
                    )
                )

        elif event.event_type == "training_completed":
            prog_code = str(event.payload.get("program_code") or "").strip()
            prog_title = str(event.payload.get("program_title") or prog_code).strip()
            if not prog_code:
                raise ValueError("training_completed requires payload.program_code")
            prog = (
                db.query(TrainingProgram)
                .filter(
                    TrainingProgram.organization_id == organization_id,
                    TrainingProgram.code == prog_code,
                )
                .first()
            )
            if not prog:
                prog = TrainingProgram(
                    organization_id=organization_id,
                    code=prog_code,
                    title=prog_title,
                    category=str(event.payload.get("category") or "general"),
                    skill_domain=event.payload.get("skill_domain"),
                    duration_hours=float(event.payload.get("duration_hours") or 0.0),
                )
                db.add(prog)
                db.flush()
            enrolled_date = _parse_iso_date(event.payload.get("enrolled_date"), ev_date)
            completed_date = _parse_iso_date(event.payload.get("completed_date"), ev_date)
            part = (
                db.query(TrainingParticipation)
                .filter(
                    TrainingParticipation.organization_id == organization_id,
                    TrainingParticipation.employee_id == emp.id,
                    TrainingParticipation.program_id == prog.id,
                    TrainingParticipation.enrolled_date == enrolled_date,
                )
                .first()
            )
            if not part:
                db.add(
                    TrainingParticipation(
                        organization_id=organization_id,
                        employee_id=emp.id,
                        program_id=prog.id,
                        enrolled_date=enrolled_date,
                        completed_date=completed_date,
                        status="completed",
                        hours_completed=float(event.payload.get("hours_completed") or prog.duration_hours),
                        score=float(event.payload["score"]) if event.payload.get("score") is not None else None,
                        source_system=event.source_system,
                    )
                )
            else:
                part.status = "completed"
                part.completed_date = completed_date
                part.hours_completed = float(event.payload.get("hours_completed") or prog.duration_hours)

        elif event.event_type == "exit_process_completed":
            exit_date = _parse_iso_date(event.payload.get("exit_date"), ev_date)
            exit_type = str(event.payload.get("exit_type") or "unknown").lower()
            if exit_type not in {"voluntary", "involuntary", "retirement", "contract_end", "unknown"}:
                exit_type = "unknown"
            emp.employment_status = "exited"
            emp.exit_date = exit_date
            existing_exit = (
                db.query(ExitRecord)
                .filter(
                    ExitRecord.organization_id == organization_id,
                    ExitRecord.employee_id == emp.id,
                    ExitRecord.exit_date == exit_date,
                )
                .first()
            )
            if not existing_exit:
                tenure = ((exit_date - emp.hire_date).days / 30.4375) if emp.hire_date else None
                db.add(
                    ExitRecord(
                        organization_id=organization_id,
                        employee_id=emp.id,
                        exit_date=exit_date,
                        exit_type=exit_type,
                        reason_category=event.payload.get("reason_category"),
                        department_id=emp.department_id,
                        location_id=emp.location_id,
                        tenure_months=round(tenure, 2) if tenure is not None else None,
                        source_system=event.source_system,
                    )
                )

        event_row.processing_status = "processed"
        db.commit()
        return {
            "status": "processed",
            "idempotency_key": idem_key,
            "event_record_id": event_row.id,
        }
    except Exception as exc:
        event_row.processing_status = "failed"
        event_row.error_message = str(exc)
        db.commit()
        raise
