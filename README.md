# TalentIQ – Workforce Analytics & Employee Attrition Intelligence Platform

TalentIQ is a production-style, multi-tenant HR analytics platform built with **FastAPI**, **SQLAlchemy 2.0**, **PostgreSQL**, **React + TypeScript + Tailwind CSS + Recharts**, **Scikit-learn**, and **Statsmodels**.

It is engineered around **data integrity**: no fabricated employee records, no fake integrations, strict separation between authorized organization data and public benchmark/training datasets, and transparent formula/denominator reporting.

## Data Integrations

1. **Zoho People HRIS** (`backend/app/integrations/zoho_people.py`)
   - Regional OAuth 2.0 (`com`, `in`, `eu`, `com.au`, `jp`) with minimum read scopes (`ZOHOPEOPLE.employee.READ`, `ZOHOPEOPLE.attendance.READ`, `ZOHOPEOPLE.leave.READ`, `ZOHOPEOPLE.forms.READ`)
   - Pagination (`sIndex` / `limit <= 200`), incremental delta sync (`modifiedtime` ms), HTTP 429 retry/backoff
   - Syncs employees, departments, locations, shifts, attendance (`attendance/getUserReport`), and leave records (`v2/leavetracker/leaves/records`)
   - Scheduled periodic polling (not second-by-second live streaming)

2. **Greenhouse Harvest API v3** (`backend/app/integrations/greenhouse_v3.py`)
   - **OAuth 2.0 Client Credentials** (`https://auth.greenhouse.io/token`) against `https://harvest.greenhouse.io/v3`
   - Explicitly blocks deprecated Harvest v1/v2 URLs
   - RFC 5988 `Link: <...>; rel="next"` cursor pagination
   - Candidate PII minimization (pseudonym ID, SHA-256 email hash, masked email)

3. **Official Public Labour-Market Benchmarks** (`backend/app/integrations/labour_market.py`)
   - U.S. BLS Public Data API v2 JOLTS series (`JTS000000000000000JOR`, `HIR`, `QUR`, `LDR`)
   - India MoSPI / PLFS official catalog metadata (`https://www.mospi.gov.in/`)
   - Stored in `labour_market_benchmarks`, strictly isolated from organization employee records

4. **Custom HR Event Collector** (`POST /api/v1/workforce/events`)
   - Authenticated via hashed per-organization `X-API-Key`
   - Idempotent deduplication by `(organization_id, source_system, idempotency_key)`
   - Supported events: `employee_onboarding_completed`, `training_completed`, `attendance_recorded`, `leave_approved`, `department_changed`, `employee_status_changed`, `exit_process_completed`

## Quick Start

### Option A: Docker Compose (PostgreSQL + FastAPI + Worker + React)

```bash
cp .env.example .env
# Edit SECRET_KEY, TOKEN_ENCRYPTION_KEY, and authorized provider credentials
docker compose up --build
```

- Frontend: `http://localhost:5173`
- Backend API & OpenAPI Docs: `http://localhost:8000/docs`

### Option B: Local Development (without Docker)

```bash
# Backend
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --reload --port 8000

# Frontend (separate terminal)
cd frontend
npm install
npm run dev
```

Run automated tests:

```bash
python -m pytest backend/app/tests/test_talentiq.py -v
```

## Historical Public Attrition ML Benchmark

The attrition ML pipeline (`backend/app/ml/attrition_pipeline.py`) trains strictly on the documented **IBM HR Analytics Employee Attrition** CSV dataset (`data_scope='public_historical'`), never mixed with real company records:

- Excludes sensitive/protected personal attributes (`Age`, `Gender`, `MaritalStatus`) and identifier/constant columns (`EmployeeNumber`, `EmployeeCount`, `Over18`, `StandardHours`).
- Uses `ColumnTransformer` + `Pipeline` fit inside the stratified training fold only (leakage-safe).
- Compares Logistic Regression, Decision Tree, Random Forest, Gradient Boosting (and XGBoost when installed).
- Reports Precision, Recall, F1, ROC-AUC, PR-AUC, Brier Score, Confusion Matrix, and calibration points.
- Produces **aggregate group-level indicators** only — never automated employee rankings or employment decisions.

## First Milestone Verification Checklist

1. Register your organization workspace on the Sign In screen.
2. Open **Data Sources**, configure Zoho People OAuth credentials, generate the OAuth authorization URL, exchange the grant code, and run **Sync Now**.
3. Verify synced counts, `last_successful_sync_at`, and headcount/attendance metrics on **Executive Overview** and **Attendance Intelligence**.

## Security & Privacy

- Fernet encryption at rest for OAuth tokens and client secrets (`provider_connections`) and employee names (`full_name_encrypted`).
- SHA-256 hashed API keys for event collector ingestion.
- bcrypt password hashing + JWT bearer auth with RBAC (`admin`, `hr_manager`, `analyst`, `executive_viewer`).
- Organization-level tenant isolation across all queries and SQL Lab views.
- Read-only SQL Lab restricting queries to approved views (`vw_*`) and blocking DDL/DML.
- Workforce cost strictly gated on `organization.payroll_authorized` AND `read_payroll` permission.
- Retention policy helper (`backend/app/services/retention.py`) for audit logs, ingestion logs, attendance, and candidate PII anonymization.
