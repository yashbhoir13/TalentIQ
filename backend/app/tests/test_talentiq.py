from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.analytics.filters import AnalyticsFilter
from backend.app.analytics.metrics import (
    compute_attendance_analytics,
    compute_recruitment_analytics,
    compute_workforce_overview,
)
from backend.app.analytics.sql_lab import execute_readonly_sql, validate_and_scope_query
from backend.app.database.base import Base
from backend.app.database.init_db import ensure_roles
from backend.app.database.session import get_db
from backend.app.database.views import create_analytical_views
from backend.app.forecasting.engine import run_workforce_forecast
from backend.app.integrations.greenhouse_v3 import (
    GreenhouseHarvestV3Client,
    sync_greenhouse_v3,
)
from backend.app.integrations.zoho_people import ZohoPeopleClient, sync_zoho_people
from backend.app.main import create_app
from backend.app.ml.attrition_pipeline import (
    EXCLUDED_PROTECTED_OR_ID_COLUMNS,
    train_and_evaluate_public_attrition,
)
from backend.app.models import Employee, Organization


@pytest.fixture()
def db_session(tmp_path: Path):
    db_file = tmp_path / "test_talentiq.db"
    engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    Base.metadata.create_all(bind=engine)
    create_analytical_views(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    ensure_roles(session)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session: Session):
    app = create_app()

    def _override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as tc:
        yield tc


def _register_org(client: TestClient, slug: str, email: str) -> tuple[str, str]:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": f"Org {slug}",
            "organization_slug": slug,
            "country_code": "IN",
            "admin_full_name": "Admin User",
            "admin_email": email,
            "admin_password": "StrongPassword!123",
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return data["access_token"], data["user"]["organization_id"]


def test_health_and_table_count(client: TestClient, db_session: Session):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    required_tables = {
        "organizations", "users", "roles", "departments", "locations", "employees",
        "employment_history", "job_positions", "candidates", "applications",
        "recruitment_stages", "interviews", "offers", "attendance_records",
        "leave_records", "shifts", "training_programs", "training_participation",
        "exit_records", "workforce_events", "attrition_predictions", "model_versions",
        "model_evaluations", "workforce_forecasts", "provider_connections",
        "ingestion_logs", "data_sync_status", "audit_logs",
    }
    present = set(Base.metadata.tables.keys())
    assert required_tables.issubset(present)


@pytest.mark.asyncio
async def test_zoho_people_oauth_and_sync_mocked(db_session: Session):
    org = Organization(name="Zoho Test Org", slug="zoho-test", country_code="IN")
    db_session.add(org)
    db_session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/people/api/forms/employee/getRecords":
            s_index = int(request.url.params.get("sIndex", 1))
            if s_index == 1:
                return httpx.Response(
                    200,
                    json={
                        "response": {
                            "result": [
                                {
                                    "1001": [
                                        {
                                            "EmployeeID": "EMP001",
                                            "FirstName": "Asha",
                                            "LastName": "Verma",
                                            "EmailID": "asha.verma@org.example",
                                            "Department": "Engineering",
                                            "Designation": "Senior Engineer",
                                            "LocationName": "Bengaluru",
                                            "Shift": "Day Shift",
                                            "Employeestatus": "Active",
                                            "Dateofjoining": "2024-01-15",
                                        }
                                    ]
                                },
                                {
                                    "1002": [
                                        {
                                            "EmployeeID": "EMP002",
                                            "FirstName": "Rohan",
                                            "LastName": "Nair",
                                            "EmailID": "rohan.nair@org.example",
                                            "Department": "Engineering",
                                            "Designation": "QA Engineer",
                                            "LocationName": "Bengaluru",
                                            "Employeestatus": "Exited",
                                            "Dateofjoining": "2023-06-01",
                                            "Dateofexit": date.today().isoformat(),
                                            "Exit_Type": "voluntary",
                                        }
                                    ]
                                },
                            ]
                        }
                    },
                )
            return httpx.Response(200, json={"response": {"result": []}})

        if request.url.path == "/people/api/attendance/getUserReport":
            return httpx.Response(
                200,
                json={
                    "response": {
                        "result": [
                            {
                                "EmployeeID": "EMP001",
                                "date": date.today().isoformat(),
                                "Status": "Present",
                                "TotalHours": "08:30",
                                "LateIn": "00:10",
                            },
                            {
                                "EmployeeID": "EMP001",
                                "date": (date.today() - timedelta(days=1)).isoformat(),
                                "Status": "Absent",
                            },
                        ]
                    }
                },
            )

        if request.url.path == "/people/api/v2/leavetracker/leaves/records":
            return httpx.Response(
                200,
                json={
                    "records": [
                        {
                            "Zoho_ID": "LV-1",
                            "EmployeeId": "EMP001",
                            "Leavetype": "Paid Leave",
                            "From": date.today().strftime("%d-%b-%Y"),
                            "To": date.today().strftime("%d-%b-%Y"),
                            "Daystaken": 1.0,
                            "ApprovalStatus": "APPROVED",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        zoho = ZohoPeopleClient(
            region="in",
            client_id="cid",
            client_secret="csec",
            access_token="tok",
            http_client=http_client,
        )
        auth_url = zoho.build_authorization_url(state="st123")
        assert "accounts.zoho.in/oauth/v2/auth" in auth_url
        assert "ZOHOPEOPLE.employee.READ" in auth_url

        res = await sync_zoho_people(db_session, organization_id=org.id, client=zoho)
        assert res["entities"]["employees"]["inserted"] == 2
        assert res["entities"]["attendance"]["inserted"] == 2
        assert res["entities"]["leave"]["inserted"] == 1

    # Verify KPIs computed strictly from synced records
    overview = compute_workforce_overview(db_session, AnalyticsFilter(organization_id=org.id))
    assert overview["kpis"]["total_headcount"] == 2
    assert overview["kpis"]["active_employees"] == 1
    assert overview["kpis"]["exits"] == 1
    assert overview["kpis"]["voluntary_exits"] == 1
    assert overview["kpis"]["attendance_rate_pct"] == 50.0
    assert overview["kpis"]["absence_rate_pct"] == 50.0


@pytest.mark.asyncio
async def test_greenhouse_v3_pagination_and_prohibition_of_v1():
    with pytest.raises(ValueError, match="v1/v2"):
        GreenhouseHarvestV3Client(
            client_id="c", client_secret="s", base_url="https://harvest.greenhouse.io/v1"
        )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url == httpx.URL("https://auth.greenhouse.io/token"):
            return httpx.Response(200, json={"access_token": "gh_tok_v3"})
        if request.url.path == "/v3/sources":
            return httpx.Response(200, json=[{"id": 10, "name": "Referral"}])
        if request.url.path == "/v3/rejection_reasons":
            return httpx.Response(200, json=[{"id": 99, "name": "Skill mismatch"}])
        if request.url.path == "/v3/jobs":
            if "cursor=page2" not in str(request.url):
                return httpx.Response(
                    200,
                    json=[{"id": 1, "name": "Backend Engineer", "status": "open", "departments": [{"name": "Engineering"}]}],
                    headers={"Link": '<https://harvest.greenhouse.io/v3/jobs?cursor=page2>; rel="next"'},
                )
            return httpx.Response(
                200,
                json=[{"id": 2, "name": "Data Analyst", "status": "open", "departments": [{"name": "Analytics"}]}],
            )
        if request.url.path == "/v3/candidates":
            return httpx.Response(
                200,
                json=[{"id": 501, "email_addresses": [{"value": "candidate@example.com"}]}],
            )
        if request.url.path == "/v3/applications":
            now = datetime.now(timezone.utc)
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 701,
                        "job_id": 1,
                        "candidate_id": 501,
                        "source_id": 10,
                        "status": "hired",
                        "current_stage": {"name": "Hired"},
                        "applied_at": (now - timedelta(days=20)).isoformat(),
                        "hired_at": now.isoformat(),
                    }
                ],
            )
        if request.url.path == "/v3/application_stages":
            return httpx.Response(200, json=[{"id": 1, "application_id": 701, "name": "Screening"}])
        if request.url.path == "/v3/interviews":
            return httpx.Response(200, json=[{"id": 801, "application_id": 701, "status": "complete"}])
        if request.url.path == "/v3/offers":
            return httpx.Response(200, json=[{"id": 901, "application_id": 701, "status": "accepted"}])
        return httpx.Response(404)

    from sqlalchemy import create_engine as ce
    eng = ce("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        org = Organization(name="GH Org", slug="gh-org")
        s.add(org)
        s.commit()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
            gh = GreenhouseHarvestV3Client(client_id="cid", client_secret="csec", http_client=hc)
            res = await sync_greenhouse_v3(s, organization_id=org.id, client=gh)
            assert res["entities"]["jobs"]["inserted"] == 2
            assert res["entities"]["applications"]["inserted"] == 1
        rec = compute_recruitment_analytics(s, AnalyticsFilter(organization_id=org.id))
        assert rec["kpis"]["open_positions"] == 2
        assert rec["kpis"]["hired"] == 1
        assert rec["kpis"]["conversion_rate_pct"] == 100.0
        assert rec["kpis"]["offer_acceptance_rate_pct"] == 100.0
        assert rec["kpis"]["avg_time_to_hire_days"] == pytest.approx(20.0, abs=0.5)


def test_event_collector_deduplication_and_tenant_isolation(client: TestClient):
    token_a, org_a = _register_org(client, "alpha", "alpha@example.com")
    token_b, org_b = _register_org(client, "beta", "beta@example.com")

    # Create API key for Org A
    key_resp = client.post(
        "/api/v1/auth/api-keys",
        json={"name": "HRIS Webhook"},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert key_resp.status_code == 201
    api_key_a = key_resp.json()["api_key"]

    ev = {
        "event_id": "evt-001",
        "event_type": "employee_onboarding_completed",
        "source_system": "internal_hris",
        "event_timestamp": datetime.now(timezone.utc).isoformat(),
        "employee_external_id": "A-100",
        "payload": {"department": "Product", "job_role": "PM", "employment_type": "full_time"},
    }
    r1 = client.post("/api/v1/workforce/events", json=ev, headers={"X-API-Key": api_key_a})
    assert r1.status_code == 202
    assert r1.json()["processed"] == 1

    # Duplicate event ignored
    r2 = client.post("/api/v1/workforce/events", json=ev, headers={"X-API-Key": api_key_a})
    assert r2.json()["duplicates_ignored"] == 1
    assert r2.json()["processed"] == 0

    # Org A sees 1 employee; Org B sees 0 (strict tenant isolation)
    ov_a = client.get("/api/v1/analytics/overview", headers={"Authorization": f"Bearer {token_a}"}).json()
    ov_b = client.get("/api/v1/analytics/overview", headers={"Authorization": f"Bearer {token_b}"}).json()
    assert ov_a["kpis"]["total_headcount"] == 1
    assert ov_b["kpis"]["total_headcount"] == 0

    # SQL Lab blocks destructive operations & unauthorized tables
    bad_drop = client.post(
        "/api/v1/analytics/sql-lab",
        json={"sql": "DROP TABLE employees"},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert bad_drop.status_code == 400

    bad_table = client.post(
        "/api/v1/analytics/sql-lab",
        json={"sql": "SELECT * FROM users"},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert bad_table.status_code == 400

    # SQL Lab allows approved views scoped strictly to Org A
    ok_sql = client.post(
        "/api/v1/analytics/sql-lab",
        json={"sql": "SELECT department_name, total_headcount FROM vw_department_summary"},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert ok_sql.status_code == 200
    assert ok_sql.json()["row_count"] == 1

    ok_sql_b = client.post(
        "/api/v1/analytics/sql-lab",
        json={"sql": "SELECT department_name, total_headcount FROM vw_department_summary"},
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert ok_sql_b.status_code == 200
    assert ok_sql_b.json()["row_count"] == 0


def test_forecasting_backtesting_and_guard(db_session: Session):
    org = Organization(name="Forecast Org", slug="fc-org")
    db_session.add(org)
    db_session.commit()

    # Empty history guard
    empty = run_workforce_forecast(db_session, organization_id=org.id, metric_name="headcount")
    assert empty["has_sufficient_history"] is False

    # Seed 12 months of deterministic test employees inside test DB only
    today = date.today()
    for i in range(12):
        hire = today - timedelta(days=30 * (12 - i))
        db_session.add(
            Employee(
                organization_id=org.id,
                employee_code=f"FC-{i}",
                pseudonym_id=f"P-{i}",
                hire_date=hire,
                employment_status="active",
            )
        )
    db_session.commit()

    res = run_workforce_forecast(db_session, organization_id=org.id, metric_name="headcount", horizon_months=6)
    assert res["has_sufficient_history"] is True
    assert len(res["forecasts"]) == 6
    assert all(p["is_forecast"] is True for p in res["forecasts"])
    assert len(res["model_comparison"]) >= 3
    assert any(m["mae"] is not None for m in res["model_comparison"])


def test_ml_pipeline_excludes_protected_attributes(db_session: Session, tmp_path: Path):
    rng = np.random.default_rng(42)
    n = 160
    overtime = rng.choice(["Yes", "No"], size=n, p=[0.35, 0.65])
    years = rng.integers(0, 12, size=n)
    prob = np.clip(0.1 + 0.35 * (overtime == "Yes") + 0.25 * (years < 2), 0.05, 0.9)
    attrition = np.where(rng.random(n) < prob, "Yes", "No")
    df = pd.DataFrame(
        {
            "Age": rng.integers(22, 60, size=n),
            "Gender": rng.choice(["Male", "Female"], size=n),
            "MaritalStatus": rng.choice(["Single", "Married"], size=n),
            "EmployeeNumber": np.arange(1, n + 1),
            "Attrition": attrition,
            "BusinessTravel": rng.choice(["Travel_Rarely", "Travel_Frequently", "Non-Travel"], size=n),
            "Department": rng.choice(["Engineering", "Sales", "HR"], size=n),
            "DistanceFromHome": rng.integers(1, 25, size=n),
            "JobLevel": rng.integers(1, 5, size=n),
            "JobRole": rng.choice(["Engineer", "Manager", "Analyst"], size=n),
            "MonthlyIncome": rng.integers(3000, 18000, size=n),
            "NumCompaniesWorked": rng.integers(0, 6, size=n),
            "OverTime": overtime,
            "PercentSalaryHike": rng.integers(11, 24, size=n),
            "TotalWorkingYears": years + rng.integers(0, 5, size=n),
            "TrainingTimesLastYear": rng.integers(0, 6, size=n),
            "YearsAtCompany": years,
            "YearsInCurrentRole": np.maximum(0, years - 1),
            "YearsSinceLastPromotion": rng.integers(0, 4, size=n),
            "YearsWithCurrManager": np.maximum(0, years - 1),
        }
    )
    csv_path = tmp_path / "ibm_test.csv"
    df.to_csv(csv_path, index=False)

    result = train_and_evaluate_public_attrition(db_session, dataset_path=str(csv_path), version_tag="test-v1")
    assert result["data_scope"] == "public_historical"
    assert len(result["evaluations"]) >= 4
    for ev in result["evaluations"]:
        assert 0.0 <= ev["roc_auc"] <= 1.0
        assert 0.0 <= ev["pr_auc"] <= 1.0
        assert set(ev["confusion_matrix"].keys()) == {"tn", "fp", "fn", "tp"}
    # Ensure protected attributes never entered feature importances
    all_feat_names = " ".join(
        f["feature"] for ev in result["evaluations"] for f in ev["feature_importances"]
    )
    for protected in ("Age", "Gender", "MaritalStatus"):
        assert protected not in all_feat_names
