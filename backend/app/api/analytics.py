from __future__ import annotations

import csv
import io
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.analytics.filters import AnalyticsFilter
from backend.app.analytics.metrics import (
    compute_attendance_analytics,
    compute_recruitment_analytics,
    compute_training_analytics,
    compute_workforce_overview,
    get_filter_options,
)
from backend.app.analytics.sql_lab import EXAMPLE_QUERIES, execute_readonly_sql
from backend.app.core.deps import CurrentUser, require_permission
from backend.app.database.session import get_db
from backend.app.database.views import ALLOWED_VIEW_NAMES
from backend.app.forecasting.engine import run_workforce_forecast
from backend.app.ml.attrition_pipeline import (
    get_public_attrition_report,
    train_and_evaluate_public_attrition,
)
from backend.app.services.audit import record_audit_log

router = APIRouter(prefix="/analytics", tags=["Workforce & Intelligence Analytics"])


class SqlQueryRequest(BaseModel):
    sql: str = Field(min_length=6, max_length=4000)


class TrainAttritionRequest(BaseModel):
    dataset_path: Optional[str] = None
    include_compensation: bool = True


def _build_filter(
    current_user: CurrentUser,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    department_id: Optional[str] = None,
    job_role: Optional[str] = None,
    employment_type: Optional[str] = None,
    location_id: Optional[str] = None,
    recruitment_source: Optional[str] = None,
    employee_status: Optional[str] = None,
) -> AnalyticsFilter:
    return AnalyticsFilter(
        organization_id=current_user.organization_id,
        start_date=start_date,
        end_date=end_date,
        department_id=department_id,
        job_role=job_role,
        employment_type=employment_type,
        location_id=location_id,
        recruitment_source=recruitment_source,
        employee_status=employee_status,
    )


@router.get("/filters")
def fetch_filters(
    current_user: CurrentUser = Depends(require_permission("read_analytics")),
    db: Session = Depends(get_db),
):
    return get_filter_options(db, current_user.organization_id)


@router.get("/overview")
def workforce_overview(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    department_id: Optional[str] = None,
    job_role: Optional[str] = None,
    employment_type: Optional[str] = None,
    location_id: Optional[str] = None,
    recruitment_source: Optional[str] = None,
    employee_status: Optional[str] = None,
    current_user: CurrentUser = Depends(require_permission("read_analytics")),
    db: Session = Depends(get_db),
):
    f = _build_filter(
        current_user,
        start_date,
        end_date,
        department_id,
        job_role,
        employment_type,
        location_id,
        recruitment_source,
        employee_status,
    )
    return compute_workforce_overview(
        db, f, include_payroll=current_user.has_permission("read_payroll")
    )


@router.get("/recruitment")
def recruitment_analytics(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    department_id: Optional[str] = None,
    location_id: Optional[str] = None,
    recruitment_source: Optional[str] = None,
    current_user: CurrentUser = Depends(require_permission("read_analytics")),
    db: Session = Depends(get_db),
):
    f = _build_filter(
        current_user,
        start_date=start_date,
        end_date=end_date,
        department_id=department_id,
        location_id=location_id,
        recruitment_source=recruitment_source,
    )
    return compute_recruitment_analytics(db, f)


@router.get("/attendance")
def attendance_analytics(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    department_id: Optional[str] = None,
    location_id: Optional[str] = None,
    job_role: Optional[str] = None,
    employment_type: Optional[str] = None,
    current_user: CurrentUser = Depends(require_permission("read_analytics")),
    db: Session = Depends(get_db),
):
    f = _build_filter(
        current_user,
        start_date=start_date,
        end_date=end_date,
        department_id=department_id,
        location_id=location_id,
        job_role=job_role,
        employment_type=employment_type,
    )
    return compute_attendance_analytics(db, f)


@router.get("/training")
def training_analytics(
    department_id: Optional[str] = None,
    location_id: Optional[str] = None,
    current_user: CurrentUser = Depends(require_permission("read_analytics")),
    db: Session = Depends(get_db),
):
    f = _build_filter(current_user, department_id=department_id, location_id=location_id)
    return compute_training_analytics(db, f)


@router.get("/attrition")
def attrition_intelligence(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    department_id: Optional[str] = None,
    location_id: Optional[str] = None,
    current_user: CurrentUser = Depends(require_permission("read_analytics")),
    db: Session = Depends(get_db),
):
    f = _build_filter(
        current_user,
        start_date=start_date,
        end_date=end_date,
        department_id=department_id,
        location_id=location_id,
    )
    org_overview = compute_workforce_overview(db, f, include_payroll=False)
    public_ml = get_public_attrition_report(db)
    return {
        "organization_historical_attrition": {
            "has_data": org_overview["has_data"],
            "exits": org_overview["kpis"]["exits"],
            "attrition_rate_pct": org_overview["kpis"]["attrition_rate_pct"],
            "voluntary_exits": org_overview["kpis"]["voluntary_exits"],
            "involuntary_exits": org_overview["kpis"]["involuntary_exits"],
            "other_exits": org_overview["kpis"]["other_exits"],
            "monthly_trend": org_overview["monthly_trend"],
        },
        "public_benchmark_ml": public_ml,
    }


@router.post("/attrition/train")
def trigger_attrition_training(
    body: TrainAttritionRequest,
    current_user: CurrentUser = Depends(require_permission("train_ml")),
    db: Session = Depends(get_db),
):
    try:
        result = train_and_evaluate_public_attrition(
            db,
            dataset_path=body.dataset_path,
            include_compensation=body.include_compensation,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    record_audit_log(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role_name,
        action="ml.attrition.trained",
        resource_type="model_version",
        resource_id=result["model_version_id"],
        details={"data_scope": "public_historical", "best_algorithm": result["best_algorithm"]},
    )
    return result


@router.get("/forecast")
def workforce_forecast(
    metric_name: str = Query(
        default="headcount",
        pattern="^(headcount|attrition_count|hiring_demand|workforce_cost)$",
    ),
    horizon_months: int = Query(default=6, ge=3, le=18),
    department_id: Optional[str] = None,
    current_user: CurrentUser = Depends(require_permission("read_analytics")),
    db: Session = Depends(get_db),
):
    return run_workforce_forecast(
        db,
        organization_id=current_user.organization_id,
        metric_name=metric_name,
        horizon_months=horizon_months,
        department_id=department_id,
    )


@router.get("/sql-lab/views")
def list_sql_views(
    current_user: CurrentUser = Depends(require_permission("run_sql_lab")),
):
    return {
        "approved_views": sorted(ALLOWED_VIEW_NAMES),
        "example_queries": EXAMPLE_QUERIES,
        "policy": "Read-only SELECT queries restricted to approved anonymized views and scoped automatically to your organization.",
    }


@router.post("/sql-lab")
def run_sql_lab_query(
    body: SqlQueryRequest,
    current_user: CurrentUser = Depends(require_permission("run_sql_lab")),
    db: Session = Depends(get_db),
):
    try:
        res = execute_readonly_sql(
            db, organization_id=current_user.organization_id, sql=body.sql
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"SQL execution error: {exc}") from exc

    record_audit_log(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role_name,
        action="sql_lab.executed",
        resource_type="analytical_view",
        details={"views": res["views_accessed"], "row_count": res["row_count"]},
    )
    return res


@router.get("/export/{view_name}")
def export_view_csv(
    view_name: str,
    current_user: CurrentUser = Depends(require_permission("export_reports")),
    db: Session = Depends(get_db),
):
    """Export an approved anonymized reporting view as CSV for Power BI / BI tools."""
    if view_name not in ALLOWED_VIEW_NAMES:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Export view '{view_name}' is not in approved Power BI views.",
        )
    result = db.execute(
        text(f"SELECT * FROM {view_name} WHERE organization_id = :org_id"),
        {"org_id": current_user.organization_id},
    )
    columns = list(result.keys())
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(columns)
    for row in result.fetchall():
        writer.writerow(row)
    output.seek(0)
    record_audit_log(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role_name,
        action="report.exported_csv",
        resource_type="analytical_view",
        resource_id=view_name,
    )
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{view_name}.csv"'},
    )
