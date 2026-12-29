from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.security import (
    decrypt_secret,
    encrypt_secret,
    mask_email,
    pseudonymize_identifier,
)
from backend.app.database.base import utcnow
from backend.app.models import (
    AttendanceRecord,
    DataSyncStatus,
    Department,
    Employee,
    ExitRecord,
    IngestionLog,
    LeaveRecord,
    Location,
    ProviderConnection,
    Shift,
)

logger = logging.getLogger(__name__)

ZOHO_REGION_DOMAINS: dict[str, tuple[str, str]] = {
    "com": ("https://accounts.zoho.com", "https://people.zoho.com/people/api"),
    "in": ("https://accounts.zoho.in", "https://people.zoho.in/people/api"),
    "eu": ("https://accounts.zoho.eu", "https://people.zoho.eu/people/api"),
    "com.au": ("https://accounts.zoho.com.au", "https://people.zoho.com.au/people/api"),
    "jp": ("https://accounts.zoho.jp", "https://people.zoho.jp/people/api"),
}

MIN_REQUIRED_SCOPES = [
    "ZOHOPEOPLE.employee.READ",
    "ZOHOPEOPLE.attendance.READ",
    "ZOHOPEOPLE.leave.READ",
    "ZOHOPEOPLE.forms.READ",
]


def _parse_date(val: Any) -> Optional[date]:
    if not val:
        return None
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s[:19], fmt).date()
        except ValueError:
            continue
    return None


def _parse_datetime(val: Any) -> Optional[datetime]:
    if not val:
        return None
    s = str(val).strip()
    for fmt in (
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%d %H:%M:%S",
        "%d-%b-%Y %H:%M:%S",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


class ZohoPeopleClient:
    """Authorized Zoho People REST API client with OAuth 2.0, pagination, incremental sync, and rate-limit handling."""

    def __init__(
        self,
        *,
        region: str = "in",
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        redirect_uri: Optional[str] = None,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        max_retries: int = 3,
    ):
        settings = get_settings()
        self.region = region.lower()
        accounts_url, people_url = ZOHO_REGION_DOMAINS.get(
            self.region, ZOHO_REGION_DOMAINS["com"]
        )
        self.accounts_base_url = accounts_url
        self.people_base_url = people_url
        self.client_id = client_id or settings.zoho_client_id
        self.client_secret = client_secret or settings.zoho_client_secret
        self.redirect_uri = redirect_uri or settings.zoho_redirect_uri
        self.access_token = access_token
        self.refresh_token = refresh_token
        self._http_client = http_client
        self.max_retries = max_retries

    def build_authorization_url(self, state: str, scopes: Optional[list[str]] = None) -> str:
        chosen_scopes = scopes or MIN_REQUIRED_SCOPES
        params = {
            "scope": ",".join(chosen_scopes),
            "client_id": self.client_id,
            "response_type": "code",
            "access_type": "offline",
            "prompt": "consent",
            "redirect_uri": self.redirect_uri,
            "state": state,
        }
        return f"{self.accounts_base_url}/oauth/v2/auth?{urlencode(params)}"

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: Optional[dict[str, str]] = None,
        params: Optional[dict[str, Any]] = None,
        data: Optional[dict[str, Any]] = None,
    ) -> httpx.Response:
        client = self._http_client or httpx.AsyncClient(timeout=30.0)
        close_after = self._http_client is None
        try:
            for attempt in range(self.max_retries):
                response = await client.request(
                    method, url, headers=headers, params=params, data=data
                )
                if response.status_code == 429:
                    retry_after = float(response.headers.get("Retry-After", str(2 ** attempt)))
                    if attempt == self.max_retries - 1:
                        return response
                    await asyncio.sleep(min(retry_after, 10.0))
                    continue
                if response.status_code >= 500 and attempt < self.max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                return response
            return response  # pragma: no cover
        finally:
            if close_after:
                await client.aclose()

    async def exchange_code(self, code: str) -> dict[str, Any]:
        resp = await self._request(
            "POST",
            f"{self.accounts_base_url}/oauth/v2/token",
            data={
                "grant_type": "authorization_code",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": self.redirect_uri,
                "code": code,
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        if "error" in payload:
            raise ValueError(f"Zoho OAuth error: {payload['error']}")
        self.access_token = payload.get("access_token")
        self.refresh_token = payload.get("refresh_token", self.refresh_token)
        return payload

    async def refresh_access_token(self) -> dict[str, Any]:
        if not self.refresh_token:
            raise ValueError("Missing Zoho refresh token.")
        resp = await self._request(
            "POST",
            f"{self.accounts_base_url}/oauth/v2/token",
            data={
                "grant_type": "refresh_token",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self.refresh_token,
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        if "error" in payload:
            raise ValueError(f"Zoho token refresh error: {payload['error']}")
        self.access_token = payload.get("access_token")
        return payload

    def _auth_headers(self) -> dict[str, str]:
        if not self.access_token:
            raise ValueError("Zoho People access token not configured.")
        return {"Authorization": f"Zoho-oauthtoken {self.access_token}"}

    async def fetch_employees_page(
        self,
        *,
        s_index: int = 1,
        limit: int = 200,
        modified_since_ms: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        limit = min(limit, 200)  # Zoho People enforces max 200 per request
        params: dict[str, Any] = {"sIndex": s_index, "limit": limit}
        if modified_since_ms:
            params["modifiedtime"] = modified_since_ms
        resp = await self._request(
            "GET",
            f"{self.people_base_url}/forms/employee/getRecords",
            headers=self._auth_headers(),
            params=params,
        )
        if resp.status_code == 429:
            raise RuntimeError("Zoho People API rate limit exceeded (HTTP 429).")
        resp.raise_for_status()
        body = resp.json()
        response_obj = body.get("response", {})
        result = response_obj.get("result", [])
        records: list[dict[str, Any]] = []
        if isinstance(result, list):
            for entry in result:
                if isinstance(entry, dict):
                    # Zoho returns [{ "<record_id>": [ {field: val, ...} ] }]
                    for rec_id, rows in entry.items():
                        if isinstance(rows, list) and rows:
                            row = dict(rows[0])
                            row.setdefault("Zoho_ID", rec_id)
                            records.append(row)
                        elif isinstance(rows, dict):
                            row = dict(rows)
                            row.setdefault("Zoho_ID", rec_id)
                            records.append(row)
        return records

    async def fetch_all_employees(
        self, modified_since_ms: Optional[int] = None
    ) -> list[dict[str, Any]]:
        all_rows: list[dict[str, Any]] = []
        s_index = 1
        limit = 200
        while True:
            page = await self.fetch_employees_page(
                s_index=s_index, limit=limit, modified_since_ms=modified_since_ms
            )
            if not page:
                break
            all_rows.extend(page)
            if len(page) < limit:
                break
            s_index += limit
        return all_rows

    async def fetch_attendance_report(
        self,
        *,
        start_date: date,
        end_date: date,
        start_index: int = 0,
    ) -> list[dict[str, Any]]:
        params = {
            "sdate": start_date.strftime("%Y-%m-%d"),
            "edate": end_date.strftime("%Y-%m-%d"),
            "dateFormat": "yyyy-MM-dd",
            "startIndex": start_index,
        }
        resp = await self._request(
            "GET",
            f"{self.people_base_url}/attendance/getUserReport",
            headers=self._auth_headers(),
            params=params,
        )
        if resp.status_code == 429:
            raise RuntimeError("Zoho People attendance API rate limit exceeded (HTTP 429).")
        resp.raise_for_status()
        body = resp.json()
        if isinstance(body, dict):
            result = body.get("response", {}).get("result", body.get("result", []))
            if isinstance(result, dict):
                return [{"employee_key": k, **v} if isinstance(v, dict) else {"employee_key": k, "days": v} for k, v in result.items()]
            if isinstance(result, list):
                return result
        return []

    async def fetch_leave_records(
        self,
        *,
        from_date: date,
        to_date: date,
        start_index: int = 0,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        limit = min(limit, 200)
        params = {
            "from": from_date.strftime("%d-%b-%Y"),
            "to": to_date.strftime("%d-%b-%Y"),
            "startIndex": start_index,
            "limit": limit,
            "dataSelect": "ALL",
        }
        resp = await self._request(
            "GET",
            f"{self.people_base_url}/v2/leavetracker/leaves/records",
            headers=self._auth_headers(),
            params=params,
        )
        if resp.status_code == 429:
            raise RuntimeError("Zoho People leave API rate limit exceeded (HTTP 429).")
        resp.raise_for_status()
        body = resp.json()
        records = body.get("records", body.get("response", {}).get("result", []))
        if isinstance(records, dict):
            return list(records.values())
        return records if isinstance(records, list) else []


def _get_or_create_department(db: Session, org_id: str, name: Optional[str]) -> Optional[Department]:
    if not name or not name.strip():
        return None
    clean = name.strip()
    code = clean.upper().replace(" ", "_")[:60]
    dept = (
        db.query(Department)
        .filter(Department.organization_id == org_id, Department.code == code)
        .first()
    )
    if not dept:
        dept = Department(
            organization_id=org_id,
            source_system="zoho_people",
            code=code,
            name=clean,
        )
        db.add(dept)
        db.flush()
    return dept


def _get_or_create_location(db: Session, org_id: str, name: Optional[str]) -> Optional[Location]:
    if not name or not name.strip():
        return None
    clean = name.strip()
    code = clean.upper().replace(" ", "_")[:60]
    loc = (
        db.query(Location)
        .filter(Location.organization_id == org_id, Location.code == code)
        .first()
    )
    if not loc:
        loc = Location(
            organization_id=org_id,
            source_system="zoho_people",
            code=code,
            name=clean,
            is_remote="remote" in clean.lower(),
        )
        db.add(loc)
        db.flush()
    return loc


def _get_or_create_shift(db: Session, org_id: str, name: Optional[str]) -> Optional[Shift]:
    if not name or not name.strip():
        return None
    clean = name.strip()
    code = clean.upper().replace(" ", "_")[:60]
    shift = (
        db.query(Shift)
        .filter(Shift.organization_id == org_id, Shift.code == code)
        .first()
    )
    if not shift:
        shift = Shift(
            organization_id=org_id,
            source_system="zoho_people",
            code=code,
            name=clean,
        )
        db.add(shift)
        db.flush()
    return shift


def _normalize_status(raw: Optional[str]) -> str:
    if not raw:
        return "active"
    s = raw.strip().lower()
    if any(k in s for k in ("exit", "terminat", "resign", "inactive", "separated")):
        return "exited"
    if "leave" in s:
        return "on_leave"
    return "active"


def _upsert_sync_status(
    db: Session,
    *,
    org_id: str,
    entity_type: str,
    status: str,
    records_delta: int = 0,
    modified_since_ms: Optional[int] = None,
    error_message: Optional[str] = None,
) -> DataSyncStatus:
    now = utcnow()
    rec = (
        db.query(DataSyncStatus)
        .filter(
            DataSyncStatus.organization_id == org_id,
            DataSyncStatus.provider == "zoho_people",
            DataSyncStatus.entity_type == entity_type,
        )
        .first()
    )
    if not rec:
        rec = DataSyncStatus(
            organization_id=org_id,
            provider="zoho_people",
            entity_type=entity_type,
        )
        db.add(rec)
    rec.last_attempt_at = now
    rec.sync_status = status
    rec.last_error = error_message
    if status == "healthy":
        rec.last_successful_sync_at = now
        rec.total_records_synced = (rec.total_records_synced or 0) + records_delta
        if modified_since_ms is not None:
            rec.modified_since_ms = modified_since_ms
    db.flush()
    return rec


async def sync_zoho_people(
    db: Session,
    *,
    organization_id: str,
    client: ZohoPeopleClient,
    connection: Optional[ProviderConnection] = None,
    attendance_days_lookback: int = 30,
) -> dict[str, Any]:
    """Run incremental Zoho People synchronization for employees, attendance, and leave."""
    summary: dict[str, Any] = {"provider": "zoho_people", "entities": {}}
    now_ms = int(utcnow().timestamp() * 1000)

    # 1. Employees
    emp_status = (
        db.query(DataSyncStatus)
        .filter(
            DataSyncStatus.organization_id == organization_id,
            DataSyncStatus.provider == "zoho_people",
            DataSyncStatus.entity_type == "employees",
        )
        .first()
    )
    emp_log = IngestionLog(
        organization_id=organization_id,
        provider_connection_id=connection.id if connection else None,
        provider="zoho_people",
        entity_type="employees",
        status="running",
    )
    db.add(emp_log)
    db.flush()

    try:
        rows = await client.fetch_all_employees(
            modified_since_ms=emp_status.modified_since_ms if emp_status else None
        )
        inserted = 0
        updated = 0
        for row in rows:
            ext_id = str(row.get("Zoho_ID") or row.get("EmployeeID") or "").strip()
            emp_code = str(row.get("EmployeeID") or ext_id).strip()
            if not emp_code:
                continue
            dept = _get_or_create_department(db, organization_id, row.get("Department"))
            loc = _get_or_create_location(db, organization_id, row.get("LocationName") or row.get("Work_Location"))
            shift = _get_or_create_shift(db, organization_id, row.get("Shift"))

            first = str(row.get("FirstName", "")).strip()
            last = str(row.get("LastName", "")).strip()
            full_name = f"{first} {last}".strip() or None
            email = row.get("EmailID") or row.get("Email")
            emp_status_val = _normalize_status(row.get("Employeestatus") or row.get("Status"))
            hire_dt = _parse_date(row.get("Dateofjoining"))
            exit_dt = _parse_date(row.get("Dateofexit"))

            emp = (
                db.query(Employee)
                .filter(
                    Employee.organization_id == organization_id,
                    Employee.employee_code == emp_code,
                )
                .first()
            )
            if not emp:
                emp = Employee(
                    organization_id=organization_id,
                    external_id=ext_id or emp_code,
                    source_system="zoho_people",
                    employee_code=emp_code,
                    pseudonym_id=pseudonymize_identifier(emp_code, organization_id),
                )
                db.add(emp)
                inserted += 1
            else:
                updated += 1

            emp.full_name_encrypted = encrypt_secret(full_name) if full_name else emp.full_name_encrypted
            emp.email_masked = mask_email(email) if email else emp.email_masked
            emp.department_id = dept.id if dept else emp.department_id
            emp.location_id = loc.id if loc else emp.location_id
            emp.shift_id = shift.id if shift else emp.shift_id
            emp.job_role = row.get("Designation") or emp.job_role
            emp.employment_type = str(row.get("Employee_type") or emp.employment_type or "full_time").lower().replace(" ", "_")
            emp.employment_status = emp_status_val
            emp.hire_date = hire_dt or emp.hire_date
            emp.exit_date = exit_dt or emp.exit_date
            emp.last_synced_at = utcnow()
            db.flush()

            if emp_status_val == "exited" and exit_dt:
                existing_exit = (
                    db.query(ExitRecord)
                    .filter(
                        ExitRecord.organization_id == organization_id,
                        ExitRecord.employee_id == emp.id,
                        ExitRecord.exit_date == exit_dt,
                    )
                    .first()
                )
                if not existing_exit:
                    tenure = ((exit_dt - emp.hire_date).days / 30.4375) if emp.hire_date else None
                    raw_exit_type = str(row.get("Exit_Type") or "unknown").lower()
                    exit_type = raw_exit_type if raw_exit_type in {"voluntary", "involuntary", "retirement", "contract_end"} else "unknown"
                    db.add(
                        ExitRecord(
                            organization_id=organization_id,
                            employee_id=emp.id,
                            exit_date=exit_dt,
                            exit_type=exit_type,
                            reason_category=row.get("Reason_for_leaving"),
                            department_id=emp.department_id,
                            location_id=emp.location_id,
                            tenure_months=round(tenure, 2) if tenure is not None else None,
                            source_system="zoho_people",
                        )
                    )

        emp_log.status = "success"
        emp_log.records_fetched = len(rows)
        emp_log.records_inserted = inserted
        emp_log.records_updated = updated
        emp_log.completed_at = utcnow()
        _upsert_sync_status(
            db,
            org_id=organization_id,
            entity_type="employees",
            status="healthy",
            records_delta=inserted,
            modified_since_ms=now_ms,
        )
        summary["entities"]["employees"] = {"fetched": len(rows), "inserted": inserted, "updated": updated}
    except Exception as exc:
        emp_log.status = "rate_limited" if "429" in str(exc) else "failed"
        emp_log.error_message = str(exc)
        emp_log.completed_at = utcnow()
        _upsert_sync_status(
            db,
            org_id=organization_id,
            entity_type="employees",
            status="error",
            error_message=str(exc),
        )
        summary["entities"]["employees"] = {"error": str(exc)}

    # 2. Attendance
    end_d = date.today()
    start_d = end_d - timedelta(days=attendance_days_lookback)
    att_log = IngestionLog(
        organization_id=organization_id,
        provider_connection_id=connection.id if connection else None,
        provider="zoho_people",
        entity_type="attendance",
        status="running",
    )
    db.add(att_log)
    db.flush()
    try:
        emp_map = {
            e.employee_code: e
            for e in db.query(Employee).filter(Employee.organization_id == organization_id).all()
        }
        emp_ext_map = {
            e.external_id: e
            for e in emp_map.values()
            if e.external_id
        }
        att_rows = await client.fetch_attendance_report(start_date=start_d, end_date=end_d)
        inserted = 0
        updated = 0
        skipped = 0
        for row in att_rows:
            emp_key = str(row.get("EmployeeID") or row.get("empId") or row.get("employee_key") or "").strip()
            emp = emp_map.get(emp_key) or emp_ext_map.get(emp_key)
            if not emp:
                skipped += 1
                continue
            att_date = _parse_date(row.get("date") or row.get("attendanceDate"))
            if not att_date:
                # Some Zoho responses nest daily records under `days`
                days = row.get("days")
                if isinstance(days, dict):
                    for day_str, day_info in days.items():
                        d_parsed = _parse_date(day_str)
                        if not d_parsed or not isinstance(day_info, dict):
                            continue
                        status_val = _normalize_attendance_status(day_info.get("Status") or day_info.get("status"))
                        existing = (
                            db.query(AttendanceRecord)
                            .filter(
                                AttendanceRecord.organization_id == organization_id,
                                AttendanceRecord.employee_id == emp.id,
                                AttendanceRecord.attendance_date == d_parsed,
                            )
                            .first()
                        )
                        hours_val = _safe_float(day_info.get("TotalHours") or day_info.get("hours"))
                        late_mins = _safe_int(day_info.get("LateIn") or day_info.get("late_minutes"))
                        if not existing:
                            db.add(
                                AttendanceRecord(
                                    organization_id=organization_id,
                                    employee_id=emp.id,
                                    shift_id=emp.shift_id,
                                    source_system="zoho_people",
                                    attendance_date=d_parsed,
                                    status=status_val,
                                    hours_worked=hours_val,
                                    late_minutes=late_mins,
                                    is_late=bool(late_mins and late_mins > 0),
                                )
                            )
                            inserted += 1
                        else:
                            existing.status = status_val
                            existing.hours_worked = hours_val
                            existing.late_minutes = late_mins
                            existing.is_late = bool(late_mins and late_mins > 0)
                            updated += 1
                continue

            status_val = _normalize_attendance_status(row.get("Status") or row.get("status"))
            hours_val = _safe_float(row.get("TotalHours") or row.get("hours_worked"))
            late_mins = _safe_int(row.get("LateIn") or row.get("late_minutes"))
            existing = (
                db.query(AttendanceRecord)
                .filter(
                    AttendanceRecord.organization_id == organization_id,
                    AttendanceRecord.employee_id == emp.id,
                    AttendanceRecord.attendance_date == att_date,
                )
                .first()
            )
            if not existing:
                db.add(
                    AttendanceRecord(
                        organization_id=organization_id,
                        employee_id=emp.id,
                        shift_id=emp.shift_id,
                        source_system="zoho_people",
                        attendance_date=att_date,
                        status=status_val,
                        check_in_at=_parse_datetime(row.get("FirstIn")),
                        check_out_at=_parse_datetime(row.get("LastOut")),
                        hours_worked=hours_val,
                        late_minutes=late_mins,
                        is_late=bool(late_mins and late_mins > 0),
                    )
                )
                inserted += 1
            else:
                existing.status = status_val
                existing.hours_worked = hours_val
                existing.late_minutes = late_mins
                existing.is_late = bool(late_mins and late_mins > 0)
                updated += 1

        att_log.status = "success"
        att_log.records_fetched = len(att_rows)
        att_log.records_inserted = inserted
        att_log.records_updated = updated
        att_log.records_skipped = skipped
        att_log.completed_at = utcnow()
        _upsert_sync_status(
            db,
            org_id=organization_id,
            entity_type="attendance",
            status="healthy",
            records_delta=inserted,
        )
        summary["entities"]["attendance"] = {"fetched": len(att_rows), "inserted": inserted, "updated": updated, "skipped": skipped}
    except Exception as exc:
        att_log.status = "rate_limited" if "429" in str(exc) else "failed"
        att_log.error_message = str(exc)
        att_log.completed_at = utcnow()
        _upsert_sync_status(
            db,
            org_id=organization_id,
            entity_type="attendance",
            status="error",
            error_message=str(exc),
        )
        summary["entities"]["attendance"] = {"error": str(exc)}

    # 3. Leave records
    leave_log = IngestionLog(
        organization_id=organization_id,
        provider_connection_id=connection.id if connection else None,
        provider="zoho_people",
        entity_type="leave",
        status="running",
    )
    db.add(leave_log)
    db.flush()
    try:
        emp_map = {
            e.employee_code: e
            for e in db.query(Employee).filter(Employee.organization_id == organization_id).all()
        }
        emp_ext_map = {e.external_id: e for e in emp_map.values() if e.external_id}
        leave_rows = await client.fetch_leave_records(from_date=start_d, to_date=end_d)
        inserted = 0
        updated = 0
        skipped = 0
        for row in leave_rows:
            ext_id = str(row.get("Zoho_ID") or row.get("id") or "").strip()
            emp_key = str(row.get("EmployeeId") or row.get("employeeId") or "").strip()
            emp = emp_map.get(emp_key) or emp_ext_map.get(emp_key)
            s_date = _parse_date(row.get("From") or row.get("fromDate"))
            e_date = _parse_date(row.get("To") or row.get("toDate")) or s_date
            if not emp or not ext_id or not s_date or not e_date:
                skipped += 1
                continue
            existing = (
                db.query(LeaveRecord)
                .filter(
                    LeaveRecord.organization_id == organization_id,
                    LeaveRecord.source_system == "zoho_people",
                    LeaveRecord.external_id == ext_id,
                )
                .first()
            )
            dur = _safe_float(row.get("Daystaken") or row.get("days"))
            if dur is None:
                dur = float(max((e_date - s_date).days + 1, 1))
            approval = str(row.get("ApprovalStatus") or "approved").lower()
            leave_type = str(row.get("Leavetype") or "General Leave")
            if not existing:
                db.add(
                    LeaveRecord(
                        organization_id=organization_id,
                        employee_id=emp.id,
                        external_id=ext_id,
                        source_system="zoho_people",
                        leave_type=leave_type,
                        start_date=s_date,
                        end_date=e_date,
                        duration_days=dur,
                        approval_status=approval,
                    )
                )
                inserted += 1
            else:
                existing.approval_status = approval
                existing.duration_days = dur
                updated += 1

        leave_log.status = "success"
        leave_log.records_fetched = len(leave_rows)
        leave_log.records_inserted = inserted
        leave_log.records_updated = updated
        leave_log.records_skipped = skipped
        leave_log.completed_at = utcnow()
        _upsert_sync_status(
            db,
            org_id=organization_id,
            entity_type="leave",
            status="healthy",
            records_delta=inserted,
        )
        summary["entities"]["leave"] = {"fetched": len(leave_rows), "inserted": inserted, "updated": updated, "skipped": skipped}
    except Exception as exc:
        leave_log.status = "rate_limited" if "429" in str(exc) else "failed"
        leave_log.error_message = str(exc)
        leave_log.completed_at = utcnow()
        _upsert_sync_status(
            db,
            org_id=organization_id,
            entity_type="leave",
            status="error",
            error_message=str(exc),
        )
        summary["entities"]["leave"] = {"error": str(exc)}

    db.commit()
    return summary


def _normalize_attendance_status(raw: Optional[str]) -> str:
    if not raw:
        return "present"
    s = raw.strip().lower()
    if "absent" in s:
        return "absent"
    if "leave" in s:
        return "on_leave"
    if "holiday" in s:
        return "holiday"
    if "weekend" in s:
        return "weekend"
    if "half" in s:
        return "half_day"
    return "present"


def _safe_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if ":" in s:
        parts = s.split(":")
        try:
            return round(float(parts[0]) + float(parts[1]) / 60.0, 2)
        except ValueError:
            return None
    try:
        return float(s)
    except ValueError:
        return None


def _safe_int(val: Any) -> Optional[int]:
    if val is None or val == "":
        return None
    if isinstance(val, int):
        return val
    s = str(val).strip()
    if ":" in s:
        parts = s.split(":")
        try:
            return int(parts[0]) * 60 + int(parts[1])
        except ValueError:
            return None
    try:
        return int(float(s))
    except ValueError:
        return None


def build_zoho_client_from_connection(conn: ProviderConnection) -> ZohoPeopleClient:
    return ZohoPeopleClient(
        region=conn.region or "in",
        client_id=decrypt_secret(conn.client_id_encrypted) if conn.client_id_encrypted else None,
        client_secret=decrypt_secret(conn.client_secret_encrypted) if conn.client_secret_encrypted else None,
        access_token=decrypt_secret(conn.access_token_encrypted) if conn.access_token_encrypted else None,
        refresh_token=decrypt_secret(conn.refresh_token_encrypted) if conn.refresh_token_encrypted else None,
    )
