from __future__ import annotations

import asyncio
import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Optional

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
    Application,
    Candidate,
    DataSyncStatus,
    Department,
    IngestionLog,
    Interview,
    JobPosition,
    Offer,
    ProviderConnection,
    RecruitmentStage,
)

NEXT_LINK_RE = re.compile(r'<([^>]+)>;\s*rel="next"', re.IGNORECASE)


def _parse_iso_dt(val: Any) -> Optional[datetime]:
    if not val:
        return None
    s = str(val).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _categorize_stage(stage_name: str) -> tuple[str, int]:
    s = (stage_name or "").lower()
    if any(k in s for k in ("hire", "hired")):
        return "hired", 5
    if "offer" in s:
        return "offer", 4
    if any(k in s for k in ("interview", "onsite", "panel", "technical", "take home")):
        return "interview", 3
    if any(k in s for k in ("screen", "phone", "review", "shortlist")):
        return "screening", 2
    return "application", 1


class GreenhouseHarvestV3Client:
    """Greenhouse Harvest API v3 client ONLY (OAuth 2.0 Client Credentials + Link cursor pagination)."""

    def __init__(
        self,
        *,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        base_url: Optional[str] = None,
        token_url: Optional[str] = None,
        access_token: Optional[str] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        max_retries: int = 3,
    ):
        settings = get_settings()
        self.base_url = (base_url or settings.greenhouse_base_url).rstrip("/")
        if "/v1" in self.base_url or "/v2" in self.base_url:
            raise ValueError("Deprecated Greenhouse Harvest v1/v2 endpoints are prohibited. Use v3.")
        self.token_url = token_url or settings.greenhouse_token_url
        self.client_id = client_id or settings.greenhouse_client_id
        self.client_secret = client_secret or settings.greenhouse_client_secret
        self.access_token = access_token
        self._http_client = http_client
        self.max_retries = max_retries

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
                resp = await client.request(
                    method, url, headers=headers, params=params, data=data
                )
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", str(2 ** attempt)))
                    if attempt == self.max_retries - 1:
                        return resp
                    await asyncio.sleep(min(retry_after, 10.0))
                    continue
                if resp.status_code >= 500 and attempt < self.max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                return resp
            return resp  # pragma: no cover
        finally:
            if close_after:
                await client.aclose()

    async def authenticate(self) -> str:
        """Obtain OAuth 2.0 Bearer token using client_credentials grant."""
        if not self.client_id or not self.client_secret:
            raise ValueError("Greenhouse Harvest v3 client_id and client_secret are required.")
        resp = await self._request(
            "POST",
            self.token_url,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        token = payload.get("access_token")
        if not token:
            raise ValueError("Greenhouse token response did not include access_token.")
        self.access_token = token
        return token

    def _headers(self) -> dict[str, str]:
        if not self.access_token:
            raise ValueError("Greenhouse access token missing. Call authenticate() first.")
        return {"Authorization": f"Bearer {self.access_token}"}

    async def fetch_paginated(
        self, path: str, *, params: Optional[dict[str, Any]] = None
    ) -> list[dict[str, Any]]:
        """Traverse Harvest v3 RFC 5988 Link rel='next' cursor pagination."""
        url: Optional[str] = f"{self.base_url}{path}"
        query = dict(params or {})
        query.setdefault("per_page", 100)
        items: list[dict[str, Any]] = []
        first_request = True
        visited_urls: set[str] = set()

        while url and url not in visited_urls:
            visited_urls.add(url)
            resp = await self._request(
                "GET",
                url,
                headers=self._headers(),
                params=query if first_request else None,
            )
            first_request = False
            if resp.status_code == 429:
                raise RuntimeError("Greenhouse Harvest v3 rate limit exceeded (HTTP 429).")
            resp.raise_for_status()
            payload = resp.json()
            if isinstance(payload, list):
                items.extend(payload)
            elif isinstance(payload, dict) and isinstance(payload.get("data"), list):
                items.extend(payload["data"])
            else:
                break

            link_header = resp.headers.get("Link", "")
            match = NEXT_LINK_RE.search(link_header)
            url = match.group(1) if match else None
        return items

    async def list_jobs(self) -> list[dict[str, Any]]:
        return await self.fetch_paginated("/jobs")

    async def list_sources(self) -> list[dict[str, Any]]:
        return await self.fetch_paginated("/sources")

    async def list_rejection_reasons(self) -> list[dict[str, Any]]:
        return await self.fetch_paginated("/rejection_reasons")

    async def list_candidates(self, updated_after: Optional[str] = None) -> list[dict[str, Any]]:
        params = {"updated_at": updated_after} if updated_after else None
        return await self.fetch_paginated("/candidates", params=params)

    async def list_applications(self, updated_after: Optional[str] = None) -> list[dict[str, Any]]:
        params = {"updated_at": updated_after} if updated_after else None
        return await self.fetch_paginated("/applications", params=params)

    async def list_application_stages(self) -> list[dict[str, Any]]:
        return await self.fetch_paginated("/application_stages")

    async def list_interviews(self) -> list[dict[str, Any]]:
        return await self.fetch_paginated("/interviews")

    async def list_offers(self) -> list[dict[str, Any]]:
        return await self.fetch_paginated("/offers")


def _upsert_gh_sync_status(
    db: Session,
    *,
    org_id: str,
    entity_type: str,
    status: str,
    records_delta: int = 0,
    cursor: Optional[str] = None,
    error_message: Optional[str] = None,
) -> None:
    now = utcnow()
    rec = (
        db.query(DataSyncStatus)
        .filter(
            DataSyncStatus.organization_id == org_id,
            DataSyncStatus.provider == "greenhouse_v3",
            DataSyncStatus.entity_type == entity_type,
        )
        .first()
    )
    if not rec:
        rec = DataSyncStatus(
            organization_id=org_id,
            provider="greenhouse_v3",
            entity_type=entity_type,
        )
        db.add(rec)
    rec.last_attempt_at = now
    rec.sync_status = status
    rec.last_error = error_message
    if status == "healthy":
        rec.last_successful_sync_at = now
        rec.total_records_synced = (rec.total_records_synced or 0) + records_delta
        if cursor:
            rec.incremental_cursor = cursor
    db.flush()


async def sync_greenhouse_v3(
    db: Session,
    *,
    organization_id: str,
    client: GreenhouseHarvestV3Client,
    connection: Optional[ProviderConnection] = None,
) -> dict[str, Any]:
    """Sync authorized Greenhouse Harvest v3 records into PostgreSQL with PII minimization."""
    summary: dict[str, Any] = {"provider": "greenhouse_v3", "entities": {}}
    if not client.access_token:
        await client.authenticate()

    log = IngestionLog(
        organization_id=organization_id,
        provider_connection_id=connection.id if connection else None,
        provider="greenhouse_v3",
        entity_type="recruitment_pipeline",
        status="running",
    )
    db.add(log)
    db.flush()

    try:
        # Sources & rejection reasons lookup maps
        sources_list = await client.list_sources()
        source_map = {str(s["id"]): s.get("name", "unknown") for s in sources_list if "id" in s}

        reasons_list = await client.list_rejection_reasons()
        reason_map = {str(r["id"]): r.get("name", "unspecified") for r in reasons_list if "id" in r}

        # 1. Jobs
        jobs_data = await client.list_jobs()
        job_by_ext: dict[str, JobPosition] = {}
        jobs_ins = 0
        for row in jobs_data:
            ext_id = str(row.get("id", "")).strip()
            if not ext_id:
                continue
            dept_id: Optional[str] = None
            depts = row.get("departments") or []
            if depts and isinstance(depts[0], dict) and depts[0].get("name"):
                d_name = str(depts[0]["name"]).strip()
                d_code = d_name.upper().replace(" ", "_")[:60]
                dept = (
                    db.query(Department)
                    .filter(Department.organization_id == organization_id, Department.code == d_code)
                    .first()
                )
                if not dept:
                    dept = Department(
                        organization_id=organization_id,
                        source_system="greenhouse_v3",
                        code=d_code,
                        name=d_name,
                    )
                    db.add(dept)
                    db.flush()
                dept_id = dept.id

            job = (
                db.query(JobPosition)
                .filter(
                    JobPosition.organization_id == organization_id,
                    JobPosition.source_system == "greenhouse_v3",
                    JobPosition.external_id == ext_id,
                )
                .first()
            )
            if not job:
                job = JobPosition(
                    organization_id=organization_id,
                    external_id=ext_id,
                    source_system="greenhouse_v3",
                    title=str(row.get("name") or "Untitled Position"),
                )
                db.add(job)
                jobs_ins += 1
            job.title = str(row.get("name") or job.title)
            job.requisition_code = row.get("requisition_id")
            job.department_id = dept_id or job.department_id
            job.status = str(row.get("status") or "open").lower()
            job.opened_at = _parse_iso_dt(row.get("opened_at") or row.get("created_at"))
            job.closed_at = _parse_iso_dt(row.get("closed_at"))
            db.flush()
            job_by_ext[ext_id] = job
        summary["entities"]["jobs"] = {"fetched": len(jobs_data), "inserted": jobs_ins}

        # 2. Candidates (PII-minimized)
        candidates_data = await client.list_candidates()
        cand_by_ext: dict[str, Candidate] = {}
        cand_ins = 0
        for row in candidates_data:
            ext_id = str(row.get("id", "")).strip()
            if not ext_id:
                continue
            emails = row.get("email_addresses") or []
            raw_email = emails[0].get("value") if (emails and isinstance(emails[0], dict)) else row.get("email")
            cand = (
                db.query(Candidate)
                .filter(
                    Candidate.organization_id == organization_id,
                    Candidate.source_system == "greenhouse_v3",
                    Candidate.external_id == ext_id,
                )
                .first()
            )
            if not cand:
                cand = Candidate(
                    organization_id=organization_id,
                    external_id=ext_id,
                    source_system="greenhouse_v3",
                    pseudonym_id=pseudonymize_identifier(ext_id, organization_id),
                )
                db.add(cand)
                cand_ins += 1
            if raw_email:
                cand.email_hash = hashlib.sha256(str(raw_email).strip().lower().encode("utf-8")).hexdigest()
                cand.email_masked = mask_email(str(raw_email))
            cand.created_external_at = _parse_iso_dt(row.get("created_at"))
            db.flush()
            cand_by_ext[ext_id] = cand
        summary["entities"]["candidates"] = {"fetched": len(candidates_data), "inserted": cand_ins}

        # 3. Applications
        apps_data = await client.list_applications()
        app_by_ext: dict[str, Application] = {}
        apps_ins = 0
        for row in apps_data:
            ext_id = str(row.get("id", "")).strip()
            if not ext_id:
                continue
            job_ref = str(row.get("job_id") or (row.get("jobs", [{}])[0].get("id") if row.get("jobs") else "")).strip()
            cand_ref = str(row.get("candidate_id") or "").strip()
            src_obj = row.get("source")
            src_id = str(row.get("source_id") or (src_obj.get("id") if isinstance(src_obj, dict) else "")).strip()
            src_name = (
                src_obj.get("public_name") or src_obj.get("name")
                if isinstance(src_obj, dict)
                else source_map.get(src_id, "unknown")
            )
            rej_obj = row.get("rejection_reason")
            rej_id = str(row.get("rejection_reason_id") or (rej_obj.get("id") if isinstance(rej_obj, dict) else "")).strip()
            rej_name = rej_obj.get("name") if isinstance(rej_obj, dict) else reason_map.get(rej_id)

            stage_obj = row.get("current_stage")
            stage_name = stage_obj.get("name") if isinstance(stage_obj, dict) else str(row.get("current_stage_name") or "Application")

            app_rec = (
                db.query(Application)
                .filter(
                    Application.organization_id == organization_id,
                    Application.source_system == "greenhouse_v3",
                    Application.external_id == ext_id,
                )
                .first()
            )
            if not app_rec:
                app_rec = Application(
                    organization_id=organization_id,
                    external_id=ext_id,
                    source_system="greenhouse_v3",
                )
                db.add(app_rec)
                apps_ins += 1
            app_rec.job_position_id = job_by_ext[job_ref].id if job_ref in job_by_ext else app_rec.job_position_id
            app_rec.candidate_id = cand_by_ext[cand_ref].id if cand_ref in cand_by_ext else app_rec.candidate_id
            app_rec.status = str(row.get("status") or "active").lower()
            app_rec.current_stage_name = stage_name
            app_rec.recruitment_source = src_name or "unknown"
            app_rec.rejection_reason = rej_name
            app_rec.applied_at = _parse_iso_dt(row.get("applied_at") or row.get("created_at"))
            app_rec.hired_at = _parse_iso_dt(row.get("hired_at"))
            app_rec.rejected_at = _parse_iso_dt(row.get("rejected_at"))
            app_rec.last_activity_at = _parse_iso_dt(row.get("last_activity_at") or row.get("updated_at"))
            db.flush()
            app_by_ext[ext_id] = app_rec
        summary["entities"]["applications"] = {"fetched": len(apps_data), "inserted": apps_ins}

        # 4. Application stages (durations)
        stages_data = await client.list_application_stages()
        stages_ins = 0
        for row in stages_data:
            app_ref = str(row.get("application_id") or "").strip()
            app_rec = app_by_ext.get(app_ref)
            if not app_rec:
                continue
            stage_name = str(row.get("name") or row.get("stage_name") or "Screening")
            cat, order = _categorize_stage(stage_name)
            entered = _parse_iso_dt(row.get("entered_at") or row.get("created_at"))
            exited = _parse_iso_dt(row.get("exited_at"))
            dur_days = ((exited - entered).total_seconds() / 86400.0) if (entered and exited and exited >= entered) else None
            ext_stage_id = str(row.get("id") or "")
            existing = (
                db.query(RecruitmentStage)
                .filter(
                    RecruitmentStage.organization_id == organization_id,
                    RecruitmentStage.application_id == app_rec.id,
                    RecruitmentStage.external_stage_id == ext_stage_id,
                )
                .first()
                if ext_stage_id
                else None
            )
            if not existing:
                db.add(
                    RecruitmentStage(
                        organization_id=organization_id,
                        application_id=app_rec.id,
                        external_stage_id=ext_stage_id or None,
                        stage_name=stage_name,
                        stage_category=cat,
                        stage_order=order,
                        entered_at=entered,
                        exited_at=exited,
                        duration_days=round(dur_days, 2) if dur_days is not None else None,
                    )
                )
                stages_ins += 1
        summary["entities"]["stages"] = {"fetched": len(stages_data), "inserted": stages_ins}

        # 5. Interviews
        interviews_data = await client.list_interviews()
        int_ins = 0
        for row in interviews_data:
            ext_id = str(row.get("id") or "").strip()
            if not ext_id:
                continue
            app_ref = str(row.get("application_id") or "").strip()
            app_rec = app_by_ext.get(app_ref)
            interview = (
                db.query(Interview)
                .filter(
                    Interview.organization_id == organization_id,
                    Interview.source_system == "greenhouse_v3",
                    Interview.external_id == ext_id,
                )
                .first()
            )
            if not interview:
                interview = Interview(
                    organization_id=organization_id,
                    external_id=ext_id,
                    source_system="greenhouse_v3",
                )
                db.add(interview)
                int_ins += 1
            interview.application_id = app_rec.id if app_rec else interview.application_id
            interview.interview_type = str(row.get("name") or row.get("interview_type") or "interview")
            interview.status = str(row.get("status") or "scheduled").lower()
            interview.scheduled_at = _parse_iso_dt(row.get("starts_at") or row.get("start_at"))
            interview.completed_at = _parse_iso_dt(row.get("ends_at") or row.get("completed_at"))
        summary["entities"]["interviews"] = {"fetched": len(interviews_data), "inserted": int_ins}

        # 6. Offers
        offers_data = await client.list_offers()
        off_ins = 0
        for row in offers_data:
            ext_id = str(row.get("id") or "").strip()
            if not ext_id:
                continue
            app_ref = str(row.get("application_id") or "").strip()
            app_rec = app_by_ext.get(app_ref)
            offer = (
                db.query(Offer)
                .filter(
                    Offer.organization_id == organization_id,
                    Offer.source_system == "greenhouse_v3",
                    Offer.external_id == ext_id,
                )
                .first()
            )
            if not offer:
                offer = Offer(
                    organization_id=organization_id,
                    external_id=ext_id,
                    source_system="greenhouse_v3",
                )
                db.add(offer)
                off_ins += 1
            offer.application_id = app_rec.id if app_rec else offer.application_id
            offer.status = str(row.get("status") or "pending").lower()
            offer.offered_at = _parse_iso_dt(row.get("sent_at") or row.get("created_at"))
            offer.resolved_at = _parse_iso_dt(row.get("resolved_at"))
            comp = row.get("salary") or row.get("compensation")
            if comp is not None:
                offer.compensation_amount_encrypted = encrypt_secret(str(comp))
            offer.currency = row.get("currency")
        summary["entities"]["offers"] = {"fetched": len(offers_data), "inserted": off_ins}

        total_fetched = sum(v.get("fetched", 0) for v in summary["entities"].values())
        total_inserted = sum(v.get("inserted", 0) for v in summary["entities"].values())
        log.status = "success"
        log.records_fetched = total_fetched
        log.records_inserted = total_inserted
        log.completed_at = utcnow()
        _upsert_gh_sync_status(
            db,
            org_id=organization_id,
            entity_type="recruitment_pipeline",
            status="healthy",
            records_delta=total_inserted,
            cursor=utcnow().isoformat(),
        )
        db.commit()
        return summary
    except Exception as exc:
        log.status = "rate_limited" if "429" in str(exc) else "failed"
        log.error_message = str(exc)
        log.completed_at = utcnow()
        _upsert_gh_sync_status(
            db,
            org_id=organization_id,
            entity_type="recruitment_pipeline",
            status="error",
            error_message=str(exc),
        )
        db.commit()
        raise


def build_greenhouse_client_from_connection(conn: ProviderConnection) -> GreenhouseHarvestV3Client:
    return GreenhouseHarvestV3Client(
        client_id=decrypt_secret(conn.client_id_encrypted) if conn.client_id_encrypted else None,
        client_secret=decrypt_secret(conn.client_secret_encrypted) if conn.client_secret_encrypted else None,
        base_url=conn.base_url or "https://harvest.greenhouse.io/v3",
        access_token=decrypt_secret(conn.access_token_encrypted) if conn.access_token_encrypted else None,
    )
