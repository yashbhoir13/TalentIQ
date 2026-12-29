from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api import analytics, auth, events, integrations
from backend.app.core.config import get_settings
from backend.app.database.init_db import init_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_database()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=f"{settings.app_name} API",
        description=(
            "TalentIQ – Real-Time Workforce Analytics & Employee Attrition Intelligence Platform. "
            "Integrates Zoho People, Greenhouse Harvest API v3, BLS/MoSPI benchmarks, and "
            "authorized custom HR events with strict org-level isolation and RBAC."
        ),
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["Health"])
    def health_check():
        return {"status": "ok", "service": settings.app_name, "version": "1.0.0"}

    prefix = settings.api_v1_prefix
    app.include_router(auth.router, prefix=prefix)
    app.include_router(events.router, prefix=prefix)
    app.include_router(integrations.router, prefix=prefix)
    app.include_router(analytics.router, prefix=prefix)
    return app


app = create_app()
