from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

# Analytical views approved for read-only SQL Lab & Power BI reporting.
# All views avoid exposing raw employee names, raw emails, or encrypted secrets.
APPROVED_SQL_VIEWS: dict[str, str] = {
    "vw_workforce_headcount": """
        CREATE VIEW IF NOT EXISTS vw_workforce_headcount AS
        SELECT
            e.organization_id,
            COALESCE(d.name, 'Unassigned') AS department_name,
            COALESCE(l.name, 'Unassigned') AS location_name,
            e.job_role,
            e.employment_type,
            e.employment_status,
            COUNT(*) AS employee_count
        FROM employees e
        LEFT JOIN departments d ON e.department_id = d.id
        LEFT JOIN locations l ON e.location_id = l.id
        GROUP BY
            e.organization_id,
            COALESCE(d.name, 'Unassigned'),
            COALESCE(l.name, 'Unassigned'),
            e.job_role,
            e.employment_type,
            e.employment_status
    """,
    "vw_department_summary": """
        CREATE VIEW IF NOT EXISTS vw_department_summary AS
        SELECT
            d.organization_id,
            d.id AS department_id,
            d.name AS department_name,
            COUNT(e.id) AS total_headcount,
            SUM(CASE WHEN e.employment_status = 'active' THEN 1 ELSE 0 END) AS active_employees,
            SUM(CASE WHEN e.employment_status = 'exited' THEN 1 ELSE 0 END) AS exited_employees
        FROM departments d
        LEFT JOIN employees e ON e.department_id = d.id
        GROUP BY d.organization_id, d.id, d.name
    """,
    "vw_recruitment_funnel": """
        CREATE VIEW IF NOT EXISTS vw_recruitment_funnel AS
        SELECT
            a.organization_id,
            COALESCE(d.name, 'Unassigned') AS department_name,
            COALESCE(j.title, 'Unassigned') AS job_title,
            a.recruitment_source,
            a.status AS application_status,
            a.current_stage_name,
            COUNT(*) AS application_count
        FROM applications a
        LEFT JOIN job_positions j ON a.job_position_id = j.id
        LEFT JOIN departments d ON j.department_id = d.id
        GROUP BY
            a.organization_id,
            COALESCE(d.name, 'Unassigned'),
            COALESCE(j.title, 'Unassigned'),
            a.recruitment_source,
            a.status,
            a.current_stage_name
    """,
    "vw_recruitment_sources": """
        CREATE VIEW IF NOT EXISTS vw_recruitment_sources AS
        SELECT
            a.organization_id,
            a.recruitment_source,
            COUNT(*) AS total_applications,
            SUM(CASE WHEN a.status = 'hired' THEN 1 ELSE 0 END) AS hires,
            SUM(CASE WHEN a.status = 'rejected' THEN 1 ELSE 0 END) AS rejected,
            SUM(CASE WHEN a.status = 'withdrawn' THEN 1 ELSE 0 END) AS withdrawn
        FROM applications a
        GROUP BY a.organization_id, a.recruitment_source
    """,
    "vw_attendance_summary": """
        CREATE VIEW IF NOT EXISTS vw_attendance_summary AS
        SELECT
            ar.organization_id,
            COALESCE(d.name, 'Unassigned') AS department_name,
            COALESCE(s.name, 'Unassigned') AS shift_name,
            ar.attendance_date,
            ar.status,
            COUNT(*) AS record_count,
            SUM(CASE WHEN ar.is_late THEN 1 ELSE 0 END) AS late_count,
            AVG(ar.hours_worked) AS avg_hours_worked
        FROM attendance_records ar
        LEFT JOIN employees e ON ar.employee_id = e.id
        LEFT JOIN departments d ON e.department_id = d.id
        LEFT JOIN shifts s ON ar.shift_id = s.id
        GROUP BY
            ar.organization_id,
            COALESCE(d.name, 'Unassigned'),
            COALESCE(s.name, 'Unassigned'),
            ar.attendance_date,
            ar.status
    """,
    "vw_leave_utilization": """
        CREATE VIEW IF NOT EXISTS vw_leave_utilization AS
        SELECT
            lr.organization_id,
            COALESCE(d.name, 'Unassigned') AS department_name,
            lr.leave_type,
            lr.approval_status,
            COUNT(*) AS leave_requests,
            SUM(lr.duration_days) AS total_leave_days
        FROM leave_records lr
        LEFT JOIN employees e ON lr.employee_id = e.id
        LEFT JOIN departments d ON e.department_id = d.id
        GROUP BY
            lr.organization_id,
            COALESCE(d.name, 'Unassigned'),
            lr.leave_type,
            lr.approval_status
    """,
    "vw_attrition_history": """
        CREATE VIEW IF NOT EXISTS vw_attrition_history AS
        SELECT
            er.organization_id,
            COALESCE(d.name, 'Unassigned') AS department_name,
            COALESCE(l.name, 'Unassigned') AS location_name,
            er.exit_type,
            er.reason_category,
            er.exit_date,
            er.tenure_months,
            COUNT(*) AS exit_count
        FROM exit_records er
        LEFT JOIN departments d ON er.department_id = d.id
        LEFT JOIN locations l ON er.location_id = l.id
        GROUP BY
            er.organization_id,
            COALESCE(d.name, 'Unassigned'),
            COALESCE(l.name, 'Unassigned'),
            er.exit_type,
            er.reason_category,
            er.exit_date,
            er.tenure_months
    """,
    "vw_training_summary": """
        CREATE VIEW IF NOT EXISTS vw_training_summary AS
        SELECT
            tp.organization_id,
            COALESCE(d.name, 'Unassigned') AS department_name,
            prog.title AS program_title,
            prog.category AS program_category,
            prog.skill_domain,
            tp.status,
            COUNT(*) AS enrollments,
            SUM(CASE WHEN tp.status = 'completed' THEN 1 ELSE 0 END) AS completions,
            SUM(tp.hours_completed) AS total_hours_completed
        FROM training_participation tp
        JOIN training_programs prog ON tp.program_id = prog.id
        LEFT JOIN employees e ON tp.employee_id = e.id
        LEFT JOIN departments d ON e.department_id = d.id
        GROUP BY
            tp.organization_id,
            COALESCE(d.name, 'Unassigned'),
            prog.title,
            prog.category,
            prog.skill_domain,
            tp.status
    """,
    "vw_powerbi_workforce_snapshot": """
        CREATE VIEW IF NOT EXISTS vw_powerbi_workforce_snapshot AS
        SELECT
            e.organization_id,
            e.pseudonym_id,
            COALESCE(d.name, 'Unassigned') AS department_name,
            COALESCE(l.name, 'Unassigned') AS location_name,
            e.job_role,
            e.job_level,
            e.employment_type,
            e.employment_status,
            e.hire_date,
            e.exit_date,
            e.recruitment_source,
            e.source_system,
            e.last_synced_at
        FROM employees e
        LEFT JOIN departments d ON e.department_id = d.id
        LEFT JOIN locations l ON e.location_id = l.id
    """,
}

ALLOWED_VIEW_NAMES: frozenset[str] = frozenset(APPROVED_SQL_VIEWS.keys())


def _normalize_sql_for_dialect(sql: str, dialect_name: str) -> str:
    if dialect_name == "postgresql":
        return sql.replace("CREATE VIEW IF NOT EXISTS", "CREATE OR REPLACE VIEW")
    return sql


def create_analytical_views(bind: Engine | Connection) -> None:
    dialect_name = bind.dialect.name
    if isinstance(bind, Engine):
        with bind.begin() as conn:
            for sql in APPROVED_SQL_VIEWS.values():
                conn.execute(text(_normalize_sql_for_dialect(sql, dialect_name)))
    else:
        for sql in APPROVED_SQL_VIEWS.values():
            bind.execute(text(_normalize_sql_for_dialect(sql, dialect_name)))
