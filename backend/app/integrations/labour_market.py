from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

import httpx
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.database.base import utcnow
from backend.app.models import LabourMarketBenchmark

# Official BLS JOLTS (Job Openings and Labor Turnover Survey) Series IDs
# Total Nonfarm, Seasonally Adjusted — published monthly (periodic, NOT real-time).
BLS_JOLTS_SERIES: dict[str, dict[str, str]] = {
    "JTS000000000000000JOR": {
        "label": "US Total Nonfarm Job Openings Rate",
        "unit": "percent",
    },
    "JTS000000000000000HIR": {
        "label": "US Total Nonfarm Hires Rate",
        "unit": "percent",
    },
    "JTS000000000000000QUR": {
        "label": "US Total Nonfarm Quits (Voluntary Turnover) Rate",
        "unit": "percent",
    },
    "JTS000000000000000LDR": {
        "label": "US Total Nonfarm Layoffs & Discharges Rate",
        "unit": "percent",
    },
}

# Official India MoSPI / PLFS metadata catalog (no fabricated figures; directs users to official periodic releases).
MOSPI_PLFS_CATALOG: list[dict[str, str]] = [
    {
        "agency": "MoSPI / NSO (India)",
        "publication": "Periodic Labour Force Survey (PLFS) – Annual & Quarterly Bulletins",
        "official_url": "https://www.mospi.gov.in/",
        "cadence": "Quarterly (urban) and Annual (national/state)",
        "note": (
            "India labour-market participation (LFPR), Worker Population Ratio (WPR), and "
            "Unemployment Rate (UR) are periodic official national statistics and are strictly "
            "separated from organization-level employee records."
        ),
    }
]


async def fetch_bls_jolts_benchmarks(
    db: Session,
    *,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    api_key: Optional[str] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    """Fetch official aggregate U.S. BLS JOLTS labour-market benchmark rates."""
    settings = get_settings()
    current_year = datetime.now().year
    s_year = start_year or (current_year - 2)
    e_year = end_year or current_year
    key = api_key if api_key is not None else settings.bls_api_key

    payload: dict[str, Any] = {
        "seriesid": list(BLS_JOLTS_SERIES.keys()),
        "startyear": str(s_year),
        "endyear": str(e_year),
    }
    if key:
        payload["registrationkey"] = key

    client = http_client or httpx.AsyncClient(timeout=30.0)
    close_after = http_client is None
    try:
        resp = await client.post(settings.bls_api_url, json=payload)
        resp.raise_for_status()
        body = resp.json()
    finally:
        if close_after:
            await client.aclose()

    if body.get("status") != "REQUEST_SUCCEEDED":
        messages = "; ".join(body.get("message", [])) or "BLS API request did not succeed."
        raise RuntimeError(messages)

    inserted = 0
    updated = 0
    series_list = body.get("Results", {}).get("series", [])
    for series_obj in series_list:
        series_id = series_obj.get("seriesID", "")
        meta = BLS_JOLTS_SERIES.get(series_id)
        if not meta:
            continue
        for item in series_obj.get("data", []):
            period_code = item.get("period", "")
            if not period_code.startswith("M") or period_code == "M13":
                continue
            try:
                year_val = int(item["year"])
                val = float(item["value"])
            except (KeyError, ValueError):
                continue
            existing = (
                db.query(LabourMarketBenchmark)
                .filter(
                    LabourMarketBenchmark.source_agency == "BLS",
                    LabourMarketBenchmark.series_id == series_id,
                    LabourMarketBenchmark.period_year == year_val,
                    LabourMarketBenchmark.period_code == period_code,
                )
                .first()
            )
            period_label = f"{item.get('periodName', period_code)} {year_val}"
            if not existing:
                db.add(
                    LabourMarketBenchmark(
                        source_agency="BLS",
                        country_code="US",
                        series_id=series_id,
                        series_label=meta["label"],
                        period_year=year_val,
                        period_code=period_code,
                        period_label=period_label,
                        value=val,
                        unit=meta["unit"],
                        release_note="Official periodic BLS JOLTS aggregate statistic (not org data).",
                        fetched_at=utcnow(),
                    )
                )
                inserted += 1
            else:
                existing.value = val
                existing.fetched_at = utcnow()
                updated += 1
    db.commit()
    return {
        "source_agency": "BLS",
        "inserted": inserted,
        "updated": updated,
        "series_requested": list(BLS_JOLTS_SERIES.keys()),
    }
