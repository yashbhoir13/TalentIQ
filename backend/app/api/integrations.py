from __future__ import annotations

import secrets
from datetime import timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.core.deps import CurrentUser, require_permission
from backend.app.core.security import encrypt_secret
from backend.app.database.base import utcnow
from backend.app.database.session import get_db
from backend.app.integrations.greenhouse_v3 import (
    GreenhouseHarvestV3Client,
    build_greenhouse_client_from_connection,
    sync_greenhouse_v3,
)
from backend.app.integrations.labour_market import (
    BLS_JOLTS_SERIES,
    MOSPI_PLFS_CATALOG,
    fetch_bls_jolts_benchmarks,
)
from backend.app.integrations.zoho_people import (
    MIN_REQUIRED_SCOPES,
    ZohoPeopleClient,
    build_zoho_client_from_connection,
    sync_zoho_people,
)
from backend.app.models import (
    DataSyncStatus,
    IngestionLog,
    LabourMarketBenchmark,
    ProviderConnection,
)
from backend.app.services.audit import record_audit_log

router = APIRouter(prefix="/integrations", tags=["Data Integrations & Sources"])


class ZohoConfigRequest(BaseModel):
    region: str = Field(default="in", pattern="^(com|in|eu|com\\.au|jp)$")
    client_id: str = Field(min_length=4)
    client_secret: str = Field(min_length=4)
    sync_interval_minutes: int = Field(default=60, ge=15, le=1440)


class ZohoTokenExchangeRequest(BaseModel):
    code: str = Field(min_length=4)


class GreenhouseConfigRequest(BaseModel):
    client_id: str = Field(min_length=4)
    client_secret: str = Field(min_length=4)
    base_url: str = Field(default="https://harvest.greenhouse.io/v3")
    sync_interval_minutes: int = Field(default=60, ge=15, le=1440)


class BLSFetchRequest(BaseModel):
    start_year: Optional[int] = None
    end_year: Optional[int] = None
    api_key: Optional[str] = None


def _get_or_init_connection(
    db: Session, org_id: str, provider: str, display_name: str
) -> ProviderConnection:
    conn = (
        db.query(ProviderConnection)
        .filter(
            ProviderConnection.organization_id == org_id,
            ProviderConnection.provider == provider,
        )
        .first()
    )
    if not conn:
        conn = ProviderConnection(
            organization_id=org_id,
            provider=provider,
            display_name=display_name,
            status="disconnected",
        )
        db.add(conn)
        db.flush()
    return conn


@router.get("/sources")
def list_data_sources(
    current_user: CurrentUser = Depends(require_permission("read_analytics")),
    db: Session = Depends(get_db),
):
    org_id = current_user.organization_id
    connections = (
        db.query(ProviderConnection)
        .filter(ProviderConnection.organization_id == org_id)
        .all()
    )
    conn_map = {c.provider: c for c in connections}

    sync_statuses = (
        db.query(DataSyncStatus)
        .filter(DataSyncStatus.organization_id == org_id)
        .all()
    )
    logs = (
        db.query(IngestionLog)
        .filter(IngestionLog.organization_id == org_id)
        .order_by(IngestionLog.started_at.desc())
        .limit(40)
        .all()
    )

    def _serialize_provider(key: str, default_name: str, api_version: str, doc_url: str) -> dict[str, Any]:
        c = conn_map.get(key)
        p_syncs = [s for s in sync_statuses if s.provider == key]
        last_ok = max(
            (s.last_successful_sync_at for s in p_syncs if s.last_successful_sync_at),
            default=None,
        )
        total_synced = sum(s.total_records_synced or 0 for s in p_syncs)
        return {
            "provider": key,
            "display_name": c.display_name if c else default_name,
            "api_version": api_version,
            "documentation_url": doc_url,
            "status": c.status if c else "disconnected",
            "region": c.region if c else None,
            "scopes": c.scopes_json if c else (MIN_REQUIRED_SCOPES if key == "zoho_people" else ["oauth2:client_credentials"]),
            "sync_interval_minutes": c.sync_interval_minutes if c else 60,
            "sync_mode": "scheduled_periodic_polling",
            "last_successful_sync_at": last_ok.isoformat() if last_ok else None,
            "total_records_synced": total_synced,
            "last_error": c.last_error_message if c else None,
            "entities": [
                {
                    "entity_type": s.entity_type,
                    "sync_status": s.sync_status,
                    "last_successful_sync_at": s.last_successful_sync_at.isoformat() if s.last_successful_sync_at else None,
                    "last_attempt_at": s.last_attempt_at.isoformat() if s.last_attempt_at else None,
                    "total_records_synced": s.total_records_synced,
                    "last_error": s.last_error,
                }
                for s in p_syncs
            ],
        }

    return {
        "providers": [
            _serialize_provider(
                "zoho_people",
                "Zoho People HRIS",
                "REST API v1/v2 (OAuth 2.0)",
                "https://www.zoho.com/people/api/overview.html",
            ),
            _serialize_provider(
                "greenhouse_v3",
                "Greenhouse Recruiting",
                "Harvest API v3 (OAuth 2.0 Client Credentials)",
                "https://developers.greenhouse.io/",
            ),
        ],
        "event_collector_endpoint": "/api/v1/workforce/events",
        "sync_history": [
            {
                "id": l.id,
                "provider": l.provider,
                "entity_type": l.entity_type,
                "status": l.status,
                "records_fetched": l.records_fetched,
                "records_inserted": l.records_inserted,
                "records_updated": l.records_updated,
                "records_skipped": l.records_skipped,
                "error_message": l.error_message,
                "started_at": l.started_at.isoformat(),
                "completed_at": l.completed_at.isoformat() if l.completed_at else None,
            }
            for l in logs
        ],
    }


@router.post("/zoho/configure")
def configure_zoho(
    body: ZohoConfigRequest,
    current_user: CurrentUser = Depends(require_permission("manage_integrations")),
    db: Session = Depends(get_db),
):
    conn = _get_or_init_connection(db, current_user.organization_id, "zoho_people", "Zoho People HRIS")
    conn.region = body.region
    conn.client_id_encrypted = encrypt_secret(body.client_id)
    conn.client_secret_encrypted = encrypt_secret(body.client_secret)
    conn.scopes_json = MIN_REQUIRED_SCOPES
    conn.sync_interval_minutes = body.sync_interval_minutes
    conn.status = "awaiting_oauth"
    conn.last_error_message = None
    db.commit()

    client = ZohoPeopleClient(region=body.region, client_id=body.client_id, client_secret=body.client_secret)
    state = secrets.token_urlsafe(24)
    auth_url = client.build_authorization_url(state=state, scopes=MIN_REQUIRED_SCOPES)
    record_audit_log(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role_name,
        action="integration.zoho.configured",
        resource_type="provider_connection",
        resource_id=conn.id,
        details={"region": body.region, "scopes": MIN_REQUIRED_SCOPES},
    )
    return {
        "status": "awaiting_oauth",
        "authorization_url": auth_url,
        "state": state,
        "scopes": MIN_REQUIRED_SCOPES,
    }


@router.post("/zoho/exchange-code")
async def exchange_zoho_code(
    body: ZohoTokenExchangeRequest,
    current_user: CurrentUser = Depends(require_permission("manage_integrations")),
    db: Session = Depends(get_db),
):
    conn = (
        db.query(ProviderConnection)
        .filter(
            ProviderConnection.organization_id == current_user.organization_id,
            ProviderConnection.provider == "zoho_people",
        )
        .first()
    )
    if not conn or not conn.client_id_encrypted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Configure Zoho People client credentials before exchanging an OAuth code.",
        )
    client = build_zoho_client_from_connection(conn)
    try:
        tokens = await client.exchange_code(body.code)
    except Exception as exc:
        conn.status = "error"
        conn.last_error_message = str(exc)
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    conn.access_token_encrypted = encrypt_secret(tokens.get("access_token", ""))
    if tokens.get("refresh_token"):
        conn.refresh_token_encrypted = encrypt_secret(tokens["refresh_token"])
    expires_in = int(tokens.get("expires_in", 3600))
    conn.token_expires_at = utcnow() + timedelta(seconds=expires_in)
    conn.status = "connected"
    conn.last_connected_at = utcnow()
    conn.last_error_message = None
    db.commit()
    return {"status": "connected", "region": conn.region}


@router.post("/zoho/sync")
async def trigger_zoho_sync(
    lookback_days: int = Query(default=30, ge=1, le=365),
    current_user: CurrentUser = Depends(require_permission("manage_integrations")),
    db: Session = Depends(get_db),
):
    conn = (
        db.query(ProviderConnection)
        .filter(
            ProviderConnection.organization_id == current_user.organization_id,
            ProviderConnection.provider == "zoho_people",
        )
        .first()
    )
    if not conn or not conn.access_token_encrypted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Zoho People is not connected. Complete OAuth authorization first.",
        )
    client = build_zoho_client_from_connection(conn)
    result = await sync_zoho_people(
        db,
        organization_id=current_user.organization_id,
        client=client,
        connection=conn,
        attendance_days_lookback=lookback_days,
    )
    record_audit_log(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role_name,
        action="integration.zoho.synced",
        resource_type="provider_connection",
        resource_id=conn.id,
        details=result,
    )
    return result


@router.post("/greenhouse/configure")
async def configure_greenhouse(
    body: GreenhouseConfigRequest,
    verify_connection: bool = Query(default=True),
    current_user: CurrentUser = Depends(require_permission("manage_integrations")),
    db: Session = Depends(get_db),
):
    if "/v1" in body.base_url or "/v2" in body.base_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Deprecated Greenhouse Harvest v1/v2 endpoints are prohibited. Use https://harvest.greenhouse.io/v3.",
        )
    conn = _get_or_init_connection(db, current_user.organization_id, "greenhouse_v3", "Greenhouse Recruiting")
    conn.base_url = body.base_url.rstrip("/")
    conn.client_id_encrypted = encrypt_secret(body.client_id)
    conn.client_secret_encrypted = encrypt_secret(body.client_secret)
    conn.sync_interval_minutes = body.sync_interval_minutes
    conn.scopes_json = ["oauth2:client_credentials", "harvest_v3"]

    if verify_connection:
        client = GreenhouseHarvestV3Client(
            client_id=body.client_id,
            client_secret=body.client_secret,
            base_url=conn.base_url,
        )
        try:
            token = await client.authenticate()
            conn.access_token_encrypted = encrypt_secret(token)
            conn.status = "connected"
            conn.last_connected_at = utcnow()
            conn.last_error_message = None
        except Exception as exc:
            conn.status = "error"
            conn.last_error_message = str(exc)
            db.commit()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Greenhouse v3 OAuth verification failed: {exc}") from exc
    else:
        conn.status = "configured"
    db.commit()
    record_audit_log(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role_name,
        action="integration.greenhouse.configured",
        resource_type="provider_connection",
        resource_id=conn.id,
        details={"status": conn.status, "base_url": conn.base_url},
    )
    return {"status": conn.status, "base_url": conn.base_url}


@router.post("/greenhouse/sync")
async def trigger_greenhouse_sync(
    current_user: CurrentUser = Depends(require_permission("manage_integrations")),
    db: Session = Depends(get_db),
):
    conn = (
        db.query(ProviderConnection)
        .filter(
            ProviderConnection.organization_id == current_user.organization_id,
            ProviderConnection.provider == "greenhouse_v3",
        )
        .first()
    )
    if not conn or not conn.client_id_encrypted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Greenhouse Harvest v3 is not configured yet.",
        )
    client = build_greenhouse_client_from_connection(conn)
    result = await sync_greenhouse_v3(
        db,
        organization_id=current_user.organization_id,
        client=client,
        connection=conn,
    )
    return result


@router.get("/benchmarks")
def get_labour_benchmarks(
    current_user: CurrentUser = Depends(require_permission("read_analytics")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(LabourMarketBenchmark)
        .order_by(LabourMarketBenchmark.series_id, LabourMarketBenchmark.period_year.desc(), LabourMarketBenchmark.period_code.desc())
        .limit(120)
        .all()
    )
    return {
        "disclaimer": (
            "Public aggregate national labour-market statistics are periodic reports, "
            "NOT real-time feeds and NOT part of your organization's employee records."
        ),
        "bls_series_catalog": BLS_JOLTS_SERIES,
        "india_mospi_plfs_catalog": MOSPI_PLFS_CATALOG,
        "stored_bls_observations": [
            {
                "source_agency": r.source_agency,
                "series_id": r.series_id,
                "series_label": r.series_label,
                "period_label": r.period_label,
                "value": r.value,
                "unit": r.unit,
                "fetched_at": r.fetched_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.post("/benchmarks/bls/refresh")
async def refresh_bls_benchmarks(
    body: BLSFetchRequest,
    current_user: CurrentUser = Depends(require_permission("manage_integrations")),
    db: Session = Depends(get_db),
):
    try:
        return await fetch_bls_jolts_benchmarks(
            db,
            start_year=body.start_year,
            end_year=body.end_year,
            api_key=body.api_key,
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
