from __future__ import annotations

import asyncio
import logging

from backend.app.core.config import get_settings
from backend.app.database.session import SessionLocal
from backend.app.integrations.greenhouse_v3 import (
    build_greenhouse_client_from_connection,
    sync_greenhouse_v3,
)
from backend.app.integrations.zoho_people import (
    build_zoho_client_from_connection,
    sync_zoho_people,
)
from backend.app.models import ProviderConnection

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("talentiq.sync_worker")


async def run_sync_cycle() -> None:
    """Execute one scheduled synchronization pass across connected providers.
    Uses periodic polling aligned with provider rate limits — NOT real-time streaming.
    """
    with SessionLocal() as db:
        connections = (
            db.query(ProviderConnection)
            .filter(ProviderConnection.status == "connected")
            .all()
        )
        for conn in connections:
            try:
                if conn.provider == "zoho_people":
                    client = build_zoho_client_from_connection(conn)
                    res = await sync_zoho_people(
                        db, organization_id=conn.organization_id, client=client, connection=conn
                    )
                    logger.info("Zoho sync completed for org=%s: %s", conn.organization_id, res)
                elif conn.provider == "greenhouse_v3":
                    client = build_greenhouse_client_from_connection(conn)
                    res = await sync_greenhouse_v3(
                        db, organization_id=conn.organization_id, client=client, connection=conn
                    )
                    logger.info("Greenhouse v3 sync completed for org=%s: %s", conn.organization_id, res)
            except Exception as exc:
                logger.error("Sync failed for provider=%s org=%s: %s", conn.provider, conn.organization_id, exc)


async def main() -> None:
    settings = get_settings()
    interval_seconds = max(settings.zoho_sync_interval_minutes, 15) * 60
    logger.info("TalentIQ scheduled sync worker started (interval=%ss).", interval_seconds)
    while True:
        if settings.enable_background_sync:
            await run_sync_cycle()
        await asyncio.sleep(interval_seconds)


if __name__ == "__main__":
    asyncio.run(main())
