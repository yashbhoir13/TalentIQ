from __future__ import annotations

import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.database.views import ALLOWED_VIEW_NAMES

FORBIDDEN_KEYWORDS_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|GRANT|REVOKE|"
    r"ATTACH|DETACH|PRAGMA|COPY|EXECUTE|EXEC|MERGE|CALL|VACUUM|REINDEX|INTO)\b",
    re.IGNORECASE,
)

TABLE_REF_RE = re.compile(r"\b(?:FROM|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_]*)", re.IGNORECASE)

EXAMPLE_QUERIES: list[dict[str, str]] = [
    {
        "title": "Historical exits by department",
        "sql": (
            "SELECT department_name, SUM(exit_count) AS total_exits "
            "FROM vw_attrition_history "
            "GROUP BY department_name ORDER BY total_exits DESC"
        ),
    },
    {
        "title": "Recruitment source performance",
        "sql": (
            "SELECT recruitment_source, total_applications, hires, rejected "
            "FROM vw_recruitment_sources ORDER BY hires DESC"
        ),
    },
    {
        "title": "Department headcount summary",
        "sql": (
            "SELECT department_name, total_headcount, active_employees, exited_employees "
            "FROM vw_department_summary ORDER BY total_headcount DESC"
        ),
    },
    {
        "title": "Leave utilization by department",
        "sql": (
            "SELECT department_name, leave_type, SUM(total_leave_days) AS days_used "
            "FROM vw_leave_utilization WHERE approval_status = 'approved' "
            "GROUP BY department_name, leave_type ORDER BY days_used DESC"
        ),
    },
    {
        "title": "Training completions by skill domain",
        "sql": (
            "SELECT skill_domain, SUM(enrollments) AS enrollments, SUM(completions) AS completions, "
            "ROUND(SUM(total_hours_completed), 1) AS hours "
            "FROM vw_training_summary GROUP BY skill_domain ORDER BY hours DESC"
        ),
    },
]


def _strip_comments(sql: str) -> str:
    # Remove -- single-line and /* */ block comments
    cleaned = re.sub(r"--.*?$", " ", sql, flags=re.MULTILINE)
    cleaned = re.sub(r"/\*.*?\*/", " ", cleaned, flags=re.DOTALL)
    return cleaned.strip()


def validate_and_scope_query(sql: str, organization_id: str) -> tuple[str, list[str]]:
    """Validate read-only SQL query and isolate approved views to the caller's organization_id."""
    if not sql or not sql.strip():
        raise ValueError("SQL query cannot be empty.")

    cleaned = _strip_comments(sql).rstrip().rstrip(";").strip()
    if ";" in cleaned:
        raise ValueError("Only a single read-only SELECT statement is permitted.")
    if not re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        raise ValueError("Only SELECT queries are allowed in Analytics SQL Lab.")
    if FORBIDDEN_KEYWORDS_RE.search(cleaned):
        raise ValueError("Query contains forbidden write or administrative SQL keyword.")

    referenced = TABLE_REF_RE.findall(cleaned)
    if not referenced:
        raise ValueError("Query must select from at least one approved analytical view.")

    # Check CTE names so they aren't misclassified as unauthorized tables
    cte_names = {
        m.group(1).lower()
        for m in re.finditer(r"(?:WITH|,)\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+AS\s*\(", cleaned, re.IGNORECASE)
    }

    used_views: list[str] = []
    for ref in referenced:
        ref_l = ref.lower()
        if ref_l in cte_names:
            continue
        if ref_l not in ALLOWED_VIEW_NAMES:
            raise ValueError(
                f"View or table '{ref}' is not approved for SQL Lab. "
                f"Allowed views: {', '.join(sorted(ALLOWED_VIEW_NAMES))}."
            )
        if ref_l not in used_views:
            used_views.append(ref_l)

    # Replace each referenced approved view with an org-scoped subquery for strict tenant isolation.
    scoped_sql = cleaned
    for view_name in sorted(used_views, key=len, reverse=True):
        scoped_sql = re.sub(
            rf"\b{re.escape(view_name)}\b",
            f"(SELECT * FROM {view_name} WHERE organization_id = :__org_id) AS {view_name}",
            scoped_sql,
            flags=re.IGNORECASE,
        )

    # Handle case where query already supplied an alias after view name: avoid double alias syntax issues
    scoped_sql = re.sub(
        r"AS\s+(vw_[a-z_]+)\s+(?:AS\s+)?([a-zA-Z_][a-zA-Z0-9_]*)",
        lambda m: m.group(0)
        if m.group(2).upper() in {"WHERE", "GROUP", "ORDER", "LIMIT", "HAVING", "JOIN", "INNER", "LEFT", "RIGHT", "ON", "UNION", "INTERSECT", "EXCEPT"}
        else f"AS {m.group(2)}",
        scoped_sql,
        flags=re.IGNORECASE,
    )
    return scoped_sql, used_views


def execute_readonly_sql(
    db: Session,
    *,
    organization_id: str,
    sql: str,
    max_rows: int = 500,
) -> dict[str, Any]:
    scoped_sql, used_views = validate_and_scope_query(sql, organization_id)
    wrapped = f"SELECT * FROM ({scoped_sql}) AS __tiq_result LIMIT :__limit"
    result = db.execute(text(wrapped), {"__org_id": organization_id, "__limit": min(max_rows, 500)})
    columns = list(result.keys())
    rows = [dict(zip(columns, row)) for row in result.fetchall()]
    return {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "views_accessed": used_views,
    }
