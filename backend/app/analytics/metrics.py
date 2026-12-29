from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.app.analytics.filters import AnalyticsFilter
from backend.app.models import (
    Application,
    AttendanceRecord,
    Department,
    Employee,
    ExitRecord,
    Interview,
    JobPosition,
    LeaveRecord,
    Location,
    Offer,
    Organization,
    RecruitmentStage,
    Shift,
    TrainingParticipation,
    TrainingProgram,
)

# Explicit formula & denominator documentation exposed via API & UI.
METRIC_FORMULAS: dict[str, dict[str, str]] = {
    "total_headcount": {
        "formula": "COUNT(employees matching filters)",
        "denominator": "None (absolute count)",
    },
    "active_employees": {
        "formula": "COUNT(employees WHERE employment_status IN ('active', 'on_leave'))",
        "denominator": "None (absolute count)",
    },
    "net_headcount_change": {
        "formula": "new_joiners_in_period - exits_in_period",
        "denominator": "None (period delta)",
    },
    "average_tenure_months": {
        "formula": "AVG((COALESCE(exit_date, as_of_date) - hire_date) / 30.4375)",
        "denominator": "Number of employees with a recorded hire_date",
    },
    "attendance_rate_pct": {
        "formula": "(present + half_day * 0.5) / (present + half_day + absent) * 100",
        "denominator": "Scheduled working-day attendance records excluding holidays/weekends/approved leave",
    },
    "absence_rate_pct": {
        "formula": "absent / (present + half_day + absent) * 100",
        "denominator": "Scheduled working-day attendance records excluding holidays/weekends/approved leave",
    },
    "leave_utilization_days_per_employee": {
        "formula": "SUM(approved leave duration_days) / active_employees",
        "denominator": "Active employees in filtered scope",
    },
    "recruitment_conversion_rate_pct": {
        "formula": "hired_applications / total_applications * 100",
        "denominator": "Total applications in filtered scope",
    },
    "time_to_hire_days": {
        "formula": "AVG((hired_at - applied_at) in days)",
        "denominator": "Hired applications with both applied_at and hired_at recorded",
    },
    "offer_acceptance_rate_pct": {
        "formula": "accepted_offers / (accepted_offers + rejected_offers) * 100",
        "denominator": "Resolved offers (accepted or rejected; excludes pending/rescinded)",
    },
    "attrition_rate_pct": {
        "formula": "exits_in_period / average_headcount_in_period * 100",
        "denominator": "Average of start-of-period and end-of-period headcount (or active headcount fallback)",
    },
    "workforce_cost": {
        "formula": "SUM(annual_cost_amount for active employees)",
        "denominator": "Calculated ONLY when organization payroll_authorized=true and cost records exist",
    },
}


def _apply_employee_filters(query, f: AnalyticsFilter):
    query = query.filter(Employee.organization_id == f.organization_id)
    if f.department_id:
        query = query.filter(Employee.department_id == f.department_id)
    if f.location_id:
        query = query.filter(Employee.location_id == f.location_id)
    if f.job_role:
        query = query.filter(Employee.job_role == f.job_role)
    if f.employment_type:
        query = query.filter(Employee.employment_type == f.employment_type)
    if f.recruitment_source:
        query = query.filter(Employee.recruitment_source == f.recruitment_source)
    if f.employee_status:
        query = query.filter(Employee.employment_status == f.employee_status)
    return query


def _period_bounds(f: AnalyticsFilter) -> tuple[date, date]:
    end_d = f.end_date or date.today()
    start_d = f.start_date or (end_d - timedelta(days=365))
    return start_d, end_d


def compute_workforce_overview(
    db: Session, f: AnalyticsFilter, *, include_payroll: bool = False
) -> dict[str, Any]:
    start_d, end_d = _period_bounds(f)
    org = db.query(Organization).filter(Organization.id == f.organization_id).first()
    employees = _apply_employee_filters(db.query(Employee), f).all()

    dept_map = {
        d.id: d.name
        for d in db.query(Department).filter(Department.organization_id == f.organization_id).all()
    }
    loc_map = {
        l.id: l.name
        for l in db.query(Location).filter(Location.organization_id == f.organization_id).all()
    }

    total_headcount = len(employees)
    active_employees = sum(1 for e in employees if e.employment_status in {"active", "on_leave"})
    new_joiners = sum(
        1 for e in employees if e.hire_date and start_d <= e.hire_date <= end_d
    )
    emp_ids = {e.id for e in employees}

    exits_q = db.query(ExitRecord).filter(
        ExitRecord.organization_id == f.organization_id,
        ExitRecord.exit_date >= start_d,
        ExitRecord.exit_date <= end_d,
    )
    if f.department_id:
        exits_q = exits_q.filter(ExitRecord.department_id == f.department_id)
    if f.location_id:
        exits_q = exits_q.filter(ExitRecord.location_id == f.location_id)
    exit_records = [x for x in exits_q.all() if (not emp_ids or x.employee_id in emp_ids)]
    exits_count = len(exit_records)

    net_change = new_joiners - exits_count

    tenures = []
    for e in employees:
        if e.hire_date:
            ref_date = e.exit_date or end_d
            if ref_date >= e.hire_date:
                tenures.append((ref_date - e.hire_date).days / 30.4375)
    avg_tenure = round(sum(tenures) / len(tenures), 2) if tenures else None

    # Headcount at start and end for attrition denominator
    hc_start = sum(
        1
        for e in employees
        if (e.hire_date is None or e.hire_date < start_d)
        and (e.exit_date is None or e.exit_date >= start_d)
    )
    hc_end = sum(
        1
        for e in employees
        if (e.hire_date is None or e.hire_date <= end_d)
        and (e.exit_date is None or e.exit_date > end_d)
    )
    avg_hc = (hc_start + hc_end) / 2.0
    attrition_rate = round((exits_count / avg_hc) * 100.0, 2) if avg_hc > 0 else None

    voluntary_exits = sum(1 for x in exit_records if x.exit_type == "voluntary")
    involuntary_exits = sum(1 for x in exit_records if x.exit_type == "involuntary")
    other_exits = exits_count - voluntary_exits - involuntary_exits

    by_dept: dict[str, int] = defaultdict(int)
    by_loc: dict[str, int] = defaultdict(int)
    by_role: dict[str, int] = defaultdict(int)
    by_emp_type: dict[str, int] = defaultdict(int)
    tenure_buckets: dict[str, int] = {
        "< 1 year": 0,
        "1-2 years": 0,
        "2-5 years": 0,
        "5+ years": 0,
    }
    for e in employees:
        by_dept[dept_map.get(e.department_id or "", "Unassigned")] += 1
        by_loc[loc_map.get(e.location_id or "", "Unassigned")] += 1
        by_role[e.job_role or "Unassigned"] += 1
        by_emp_type[e.employment_type or "unknown"] += 1
        if e.hire_date:
            yrs = ((e.exit_date or end_d) - e.hire_date).days / 365.25
            if yrs < 1:
                tenure_buckets["< 1 year"] += 1
            elif yrs < 2:
                tenure_buckets["1-2 years"] += 1
            elif yrs < 5:
                tenure_buckets["2-5 years"] += 1
            else:
                tenure_buckets["5+ years"] += 1

    # Workforce cost strictly gated on payroll authorization + RBAC
    workforce_cost: Optional[float] = None
    workforce_cost_note = "Payroll data not authorized or unavailable."
    if org and org.payroll_authorized and include_payroll:
        cost_vals = [
            float(e.annual_cost_amount)
            for e in employees
            if e.employment_status in {"active", "on_leave"} and e.annual_cost_amount is not None
        ]
        if cost_vals:
            workforce_cost = round(sum(cost_vals), 2)
            workforce_cost_note = f"Computed from {len(cost_vals)} authorized payroll records."
        else:
            workforce_cost_note = "Payroll authorized, but no compensation records stored yet."

    # Monthly headcount trend over last 12 months inside bounds
    monthly_trend: list[dict[str, Any]] = []
    if employees:
        cursor = date(start_d.year, start_d.month, 1)
        end_month = date(end_d.year, end_d.month, 1)
        while cursor <= end_month:
            next_month = (
                date(cursor.year + 1, 1, 1)
                if cursor.month == 12
                else date(cursor.year, cursor.month + 1, 1)
            )
            month_end = next_month - timedelta(days=1)
            hc_m = sum(
                1
                for e in employees
                if (e.hire_date is None or e.hire_date <= month_end)
                and (e.exit_date is None or e.exit_date > month_end)
            )
            joined_m = sum(1 for e in employees if e.hire_date and cursor <= e.hire_date <= month_end)
            exited_m = sum(1 for x in exit_records if cursor <= x.exit_date <= month_end)
            monthly_trend.append(
                {
                    "period": cursor.strftime("%Y-%m"),
                    "headcount": hc_m,
                    "joiners": joined_m,
                    "exits": exited_m,
                }
            )
            cursor = next_month

    attendance_summary = compute_attendance_analytics(db, f)
    recruitment_summary = compute_recruitment_analytics(db, f)

    return {
        "has_data": total_headcount > 0,
        "period": {"start_date": start_d.isoformat(), "end_date": end_d.isoformat()},
        "kpis": {
            "total_headcount": total_headcount,
            "active_employees": active_employees,
            "new_joiners": new_joiners,
            "exits": exits_count,
            "net_headcount_change": net_change,
            "average_tenure_months": avg_tenure,
            "attrition_rate_pct": attrition_rate,
            "voluntary_exits": voluntary_exits,
            "involuntary_exits": involuntary_exits,
            "other_exits": other_exits,
            "attendance_rate_pct": attendance_summary["kpis"]["attendance_rate_pct"],
            "absence_rate_pct": attendance_summary["kpis"]["absence_rate_pct"],
            "leave_utilization_days_per_employee": attendance_summary["kpis"]["leave_utilization_days_per_employee"],
            "recruitment_conversion_rate_pct": recruitment_summary["kpis"]["conversion_rate_pct"],
            "time_to_hire_days": recruitment_summary["kpis"]["avg_time_to_hire_days"],
            "offer_acceptance_rate_pct": recruitment_summary["kpis"]["offer_acceptance_rate_pct"],
            "workforce_cost": workforce_cost,
            "workforce_cost_note": workforce_cost_note,
        },
        "distributions": {
            "by_department": [{"name": k, "count": v} for k, v in sorted(by_dept.items(), key=lambda x: -x[1])],
            "by_location": [{"name": k, "count": v} for k, v in sorted(by_loc.items(), key=lambda x: -x[1])],
            "by_job_role": [{"name": k, "count": v} for k, v in sorted(by_role.items(), key=lambda x: -x[1])[:20]],
            "by_employment_type": [{"name": k, "count": v} for k, v in sorted(by_emp_type.items(), key=lambda x: -x[1])],
            "by_tenure": [{"band": k, "count": v} for k, v in tenure_buckets.items()],
        },
        "monthly_trend": monthly_trend,
        "formulas": METRIC_FORMULAS,
    }


def compute_recruitment_analytics(db: Session, f: AnalyticsFilter) -> dict[str, Any]:
    start_d, end_d = _period_bounds(f)
    jobs_q = db.query(JobPosition).filter(JobPosition.organization_id == f.organization_id)
    if f.department_id:
        jobs_q = jobs_q.filter(JobPosition.department_id == f.department_id)
    if f.location_id:
        jobs_q = jobs_q.filter(JobPosition.location_id == f.location_id)
    jobs = jobs_q.all()
    job_map = {j.id: j for j in jobs}
    dept_map = {
        d.id: d.name
        for d in db.query(Department).filter(Department.organization_id == f.organization_id).all()
    }

    apps_q = db.query(Application).filter(Application.organization_id == f.organization_id)
    if f.recruitment_source:
        apps_q = apps_q.filter(Application.recruitment_source == f.recruitment_source)
    apps = apps_q.all()
    if f.department_id or f.location_id:
        apps = [a for a in apps if a.job_position_id in job_map]
    if f.start_date or f.end_date:
        apps = [
            a
            for a in apps
            if a.applied_at is None or (start_d <= a.applied_at.date() <= end_d)
        ]

    app_ids = {a.id for a in apps}
    stages = [
        s
        for s in db.query(RecruitmentStage)
        .filter(RecruitmentStage.organization_id == f.organization_id)
        .all()
        if s.application_id in app_ids
    ]
    interviews = [
        i
        for i in db.query(Interview)
        .filter(Interview.organization_id == f.organization_id)
        .all()
        if (i.application_id is None or i.application_id in app_ids)
    ]
    offers = [
        o
        for o in db.query(Offer)
        .filter(Offer.organization_id == f.organization_id)
        .all()
        if (o.application_id is None or o.application_id in app_ids)
    ]

    total_apps = len(apps)
    hired_apps = [a for a in apps if a.status == "hired"]
    rejected_apps = sum(1 for a in apps if a.status == "rejected")
    withdrawn_apps = sum(1 for a in apps if a.status == "withdrawn")
    open_positions = sum(1 for j in jobs if j.status == "open")

    shortlisted_ids = {s.application_id for s in stages if s.stage_category in {"screening", "interview", "offer", "hired"}}
    shortlisted = len(shortlisted_ids) or sum(
        1 for a in apps if any(k in a.current_stage_name.lower() for k in ("screen", "interview", "offer", "hire"))
    )
    interviews_scheduled = len(interviews)
    offers_issued = len(offers)
    offers_accepted = sum(1 for o in offers if o.status == "accepted")
    offers_rejected = sum(1 for o in offers if o.status == "rejected")

    tth_days = [
        (a.hired_at - a.applied_at).total_seconds() / 86400.0
        for a in hired_apps
        if a.hired_at and a.applied_at and a.hired_at >= a.applied_at
    ]
    avg_tth = round(sum(tth_days) / len(tth_days), 1) if tth_days else None
    conversion_rate = round((len(hired_apps) / total_apps) * 100.0, 2) if total_apps > 0 else None
    resolved_offers = offers_accepted + offers_rejected
    offer_accept_rate = round((offers_accepted / resolved_offers) * 100.0, 2) if resolved_offers > 0 else None

    funnel = [
        {"stage": "Application", "count": total_apps},
        {"stage": "Screening", "count": shortlisted},
        {"stage": "Interview", "count": len({i.application_id for i in interviews if i.application_id}) or interviews_scheduled},
        {"stage": "Offer", "count": offers_issued},
        {"stage": "Hired", "count": len(hired_apps)},
    ]

    # Average days in each stage
    stage_durations: dict[str, list[float]] = defaultdict(list)
    for s in stages:
        if s.duration_days is not None:
            stage_durations[s.stage_name].append(s.duration_days)
    avg_stage_time = [
        {"stage": k, "avg_days": round(sum(v) / len(v), 1), "samples": len(v)}
        for k, v in sorted(stage_durations.items(), key=lambda x: -len(x[1]))
    ]

    # Source comparison
    source_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"applications": 0, "hires": 0, "rejected": 0})
    for a in apps:
        src = a.recruitment_source or "unknown"
        source_stats[src]["applications"] += 1
        if a.status == "hired":
            source_stats[src]["hires"] += 1
        elif a.status == "rejected":
            source_stats[src]["rejected"] += 1
    by_source = [
        {
            "source": k,
            **v,
            "conversion_rate_pct": round((v["hires"] / v["applications"]) * 100.0, 2) if v["applications"] else 0.0,
        }
        for k, v in sorted(source_stats.items(), key=lambda x: -x[1]["applications"])
    ]

    # Job-level summary
    job_apps_count: dict[str, dict[str, int]] = defaultdict(lambda: {"applications": 0, "hires": 0})
    for a in apps:
        if a.job_position_id:
            job_apps_count[a.job_position_id]["applications"] += 1
            if a.status == "hired":
                job_apps_count[a.job_position_id]["hires"] += 1
    by_job = [
        {
            "job_id": j.id,
            "title": j.title,
            "department": dept_map.get(j.department_id or "", "Unassigned"),
            "status": j.status,
            "applications": job_apps_count[j.id]["applications"],
            "hires": job_apps_count[j.id]["hires"],
        }
        for j in jobs
    ]

    return {
        "has_data": (total_apps > 0 or len(jobs) > 0),
        "kpis": {
            "open_positions": open_positions,
            "total_applications": total_apps,
            "shortlisted": shortlisted,
            "interviews_scheduled": interviews_scheduled,
            "offers_issued": offers_issued,
            "offers_accepted": offers_accepted,
            "rejected": rejected_apps,
            "withdrawn": withdrawn_apps,
            "hired": len(hired_apps),
            "conversion_rate_pct": conversion_rate,
            "avg_time_to_hire_days": avg_tth,
            "offer_acceptance_rate_pct": offer_accept_rate,
        },
        "funnel": funnel,
        "avg_stage_time": avg_stage_time,
        "by_source": by_source,
        "by_job": by_job,
    }


def compute_attendance_analytics(db: Session, f: AnalyticsFilter) -> dict[str, Any]:
    start_d, end_d = _period_bounds(f)
    employees = _apply_employee_filters(db.query(Employee), f).all()
    emp_map = {e.id: e for e in employees}
    emp_ids = set(emp_map.keys())
    active_count = sum(1 for e in employees if e.employment_status in {"active", "on_leave"})

    dept_map = {
        d.id: d.name
        for d in db.query(Department).filter(Department.organization_id == f.organization_id).all()
    }
    shift_map = {
        s.id: s.name
        for s in db.query(Shift).filter(Shift.organization_id == f.organization_id).all()
    }

    att_records = [
        r
        for r in db.query(AttendanceRecord)
        .filter(
            AttendanceRecord.organization_id == f.organization_id,
            AttendanceRecord.attendance_date >= start_d,
            AttendanceRecord.attendance_date <= end_d,
        )
        .all()
        if r.employee_id in emp_ids
    ]

    leave_records = [
        lr
        for lr in db.query(LeaveRecord)
        .filter(
            LeaveRecord.organization_id == f.organization_id,
            LeaveRecord.start_date <= end_d,
            LeaveRecord.end_date >= start_d,
        )
        .all()
        if lr.employee_id in emp_ids
    ]

    present = sum(1 for r in att_records if r.status == "present")
    half_day = sum(1 for r in att_records if r.status == "half_day")
    absent = sum(1 for r in att_records if r.status == "absent")
    on_leave = sum(1 for r in att_records if r.status == "on_leave")
    late_arrivals = sum(1 for r in att_records if r.is_late)
    working_total = present + half_day + absent

    att_rate = round(((present + half_day * 0.5) / working_total) * 100.0, 2) if working_total > 0 else None
    abs_rate = round((absent / working_total) * 100.0, 2) if working_total > 0 else None

    approved_leave_days = sum(lr.duration_days for lr in leave_records if lr.approval_status == "approved")
    leave_util = round(approved_leave_days / active_count, 2) if (active_count > 0 and leave_records) else None

    # Daily & monthly aggregates
    daily: dict[str, dict[str, int]] = defaultdict(lambda: {"present": 0, "absent": 0, "on_leave": 0, "late": 0})
    monthly: dict[str, dict[str, int]] = defaultdict(lambda: {"present": 0, "absent": 0, "on_leave": 0, "late": 0})
    by_dept: dict[str, dict[str, int]] = defaultdict(lambda: {"present": 0, "half_day": 0, "absent": 0, "on_leave": 0})
    by_shift: dict[str, dict[str, int]] = defaultdict(lambda: {"present": 0, "half_day": 0, "absent": 0, "late": 0})

    for r in att_records:
        d_key = r.attendance_date.isoformat()
        m_key = r.attendance_date.strftime("%Y-%m")
        emp = emp_map.get(r.employee_id)
        d_name = dept_map.get(emp.department_id or "", "Unassigned") if emp else "Unassigned"
        s_name = shift_map.get(r.shift_id or "", "Unassigned")
        if r.status in {"present", "absent", "on_leave"}:
            daily[d_key][r.status] += 1
            monthly[m_key][r.status] += 1
        if r.is_late:
            daily[d_key]["late"] += 1
            monthly[m_key]["late"] += 1
            by_shift[s_name]["late"] += 1
        if r.status in {"present", "half_day", "absent", "on_leave"}:
            by_dept[d_name][r.status] += 1
        if r.status in {"present", "half_day", "absent"}:
            by_shift[s_name][r.status] += 1

    leave_by_type: dict[str, float] = defaultdict(float)
    for lr in leave_records:
        if lr.approval_status == "approved":
            leave_by_type[lr.leave_type] += lr.duration_days

    return {
        "has_data": (len(att_records) > 0 or len(leave_records) > 0),
        "governance_note": (
            "Attendance and approved leave metrics reflect aggregate operational patterns only. "
            "Individual absences or approved leaves are never scored as employee productivity or poor performance."
        ),
        "kpis": {
            "total_records": len(att_records),
            "present_count": present,
            "absent_count": absent,
            "on_leave_count": on_leave,
            "late_arrivals_count": late_arrivals,
            "attendance_rate_pct": att_rate,
            "absence_rate_pct": abs_rate,
            "approved_leave_days": round(approved_leave_days, 1),
            "leave_utilization_days_per_employee": leave_util,
        },
        "daily_trend": [{"date": k, **v} for k, v in sorted(daily.items())[-60:]],
        "monthly_trend": [{"period": k, **v} for k, v in sorted(monthly.items())],
        "by_department": [
            {
                "department": k,
                **v,
                "attendance_rate_pct": (
                    round(((v["present"] + v["half_day"] * 0.5) / (v["present"] + v["half_day"] + v["absent"])) * 100.0, 2)
                    if (v["present"] + v["half_day"] + v["absent"]) > 0
                    else None
                ),
            }
            for k, v in sorted(by_dept.items())
        ],
        "by_shift": [
            {
                "shift": k,
                **v,
                "attendance_rate_pct": (
                    round(((v["present"] + v["half_day"] * 0.5) / (v["present"] + v["half_day"] + v["absent"])) * 100.0, 2)
                    if (v["present"] + v["half_day"] + v["absent"]) > 0
                    else None
                ),
            }
            for k, v in sorted(by_shift.items())
        ],
        "leave_by_type": [{"leave_type": k, "days": round(v, 1)} for k, v in sorted(leave_by_type.items(), key=lambda x: -x[1])],
    }


def compute_training_analytics(db: Session, f: AnalyticsFilter) -> dict[str, Any]:
    employees = _apply_employee_filters(db.query(Employee), f).all()
    emp_map = {e.id: e for e in employees}
    emp_ids = set(emp_map.keys())
    dept_map = {
        d.id: d.name
        for d in db.query(Department).filter(Department.organization_id == f.organization_id).all()
    }
    prog_map = {
        p.id: p
        for p in db.query(TrainingProgram).filter(TrainingProgram.organization_id == f.organization_id).all()
    }
    participations = [
        p
        for p in db.query(TrainingParticipation)
        .filter(TrainingParticipation.organization_id == f.organization_id)
        .all()
        if p.employee_id in emp_ids
    ]

    total_enrollments = len(participations)
    completed = sum(1 for p in participations if p.status == "completed")
    unique_participants = len({p.employee_id for p in participations})
    total_hours = round(sum(p.hours_completed for p in participations), 1)
    completion_rate = round((completed / total_enrollments) * 100.0, 2) if total_enrollments else None
    participation_rate = (
        round((unique_participants / len(employees)) * 100.0, 2)
        if employees
        else None
    )

    by_dept: dict[str, dict[str, float]] = defaultdict(lambda: {"enrollments": 0, "completions": 0, "hours": 0.0})
    by_skill: dict[str, dict[str, float]] = defaultdict(lambda: {"enrollments": 0, "completions": 0, "hours": 0.0})
    for p in participations:
        emp = emp_map.get(p.employee_id)
        d_name = dept_map.get(emp.department_id or "", "Unassigned") if emp else "Unassigned"
        prog = prog_map.get(p.program_id)
        skill = (prog.skill_domain or prog.category) if prog else "general"
        by_dept[d_name]["enrollments"] += 1
        by_skill[skill]["enrollments"] += 1
        by_dept[d_name]["hours"] += p.hours_completed
        by_skill[skill]["hours"] += p.hours_completed
        if p.status == "completed":
            by_dept[d_name]["completions"] += 1
            by_skill[skill]["completions"] += 1

    return {
        "has_data": total_enrollments > 0,
        "kpis": {
            "total_programs": len(prog_map),
            "total_enrollments": total_enrollments,
            "completed_courses": completed,
            "unique_participants": unique_participants,
            "completion_rate_pct": completion_rate,
            "participation_rate_pct": participation_rate,
            "total_training_hours": total_hours,
        },
        "by_department": [
            {"department": k, "enrollments": int(v["enrollments"]), "completions": int(v["completions"]), "hours": round(v["hours"], 1)}
            for k, v in sorted(by_dept.items(), key=lambda x: -x[1]["hours"])
        ],
        "by_skill_domain": [
            {"skill_domain": k, "enrollments": int(v["enrollments"]), "completions": int(v["completions"]), "hours": round(v["hours"], 1)}
            for k, v in sorted(by_skill.items(), key=lambda x: -x[1]["hours"])
        ],
    }


def get_filter_options(db: Session, org_id: str) -> dict[str, Any]:
    depts = db.query(Department).filter(Department.organization_id == org_id).order_by(Department.name).all()
    locs = db.query(Location).filter(Location.organization_id == org_id).order_by(Location.name).all()
    emps = db.query(Employee).filter(Employee.organization_id == org_id).all()
    apps = db.query(Application).filter(Application.organization_id == org_id).all()

    roles = sorted({e.job_role for e in emps if e.job_role})
    emp_types = sorted({e.employment_type for e in emps if e.employment_type})
    statuses = sorted({e.employment_status for e in emps if e.employment_status})
    sources = sorted(
        {*(e.recruitment_source for e in emps if e.recruitment_source), *(a.recruitment_source for a in apps if a.recruitment_source)}
    )
    return {
        "departments": [{"id": d.id, "name": d.name} for d in depts],
        "locations": [{"id": l.id, "name": l.name} for l in locs],
        "job_roles": roles,
        "employment_types": emp_types,
        "employee_statuses": statuses,
        "recruitment_sources": sources,
    }
