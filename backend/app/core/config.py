from __future__ import annotations

import base64
import hashlib
import secrets
from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_dev_secret() -> str:
    return secrets.token_urlsafe(48)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "TalentIQ"
    app_env: str = "development"
    app_debug: bool = False
    api_v1_prefix: str = "/api/v1"

    secret_key: str = Field(default_factory=_default_dev_secret)
    token_encryption_key: str = ""
    access_token_expire_minutes: int = 60
    jwt_algorithm: str = "HS256"

    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # Default local URL points to PostgreSQL; override with sqlite:///./talentiq_local.db when running without Postgres
    database_url: str = "sqlite:///./talentiq_local.db"

    bootstrap_org_name: str = ""
    bootstrap_org_slug: str = ""
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""

    # Zoho People OAuth 2.0 (minimum read scopes)
    zoho_region: str = "in"
    zoho_client_id: str = ""
    zoho_client_secret: str = ""
    zoho_redirect_uri: str = "http://localhost:8000/api/v1/integrations/zoho/callback"
    zoho_oauth_scopes: str = (
        "ZOHOPEOPLE.employee.READ,ZOHOPEOPLE.attendance.READ,"
        "ZOHOPEOPLE.leave.READ,ZOHOPEOPLE.forms.READ"
    )
    zoho_sync_interval_minutes: int = 60

    # Greenhouse Harvest API v3 (OAuth 2.0 Client Credentials ONLY)
    greenhouse_base_url: str = "https://harvest.greenhouse.io/v3"
    greenhouse_token_url: str = "https://auth.greenhouse.io/token"
    greenhouse_client_id: str = ""
    greenhouse_client_secret: str = ""
    greenhouse_sync_interval_minutes: int = 60

    # Public labour-market APIs
    bls_api_url: str = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
    bls_api_key: str = ""

    event_collector_max_batch: int = 500

    # Data retention policies (days)
    retention_audit_logs_days: int = 730
    retention_ingestion_logs_days: int = 180
    retention_attendance_days: int = 1095
    retention_candidate_pii_days: int = 365

    enable_background_sync: bool = False
    redis_url: str = ""

    public_attrition_dataset_path: str = (
        "backend/data/public/WA_Fn-UseC_-HR-Employee-Attrition.csv"
    )
    ml_artifacts_dir: str = "backend/ml_artifacts"

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def derived_fernet_key(self) -> bytes:
        if self.token_encryption_key:
            return self.token_encryption_key.encode("utf-8")
        digest = hashlib.sha256(self.secret_key.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest)

    @property
    def zoho_accounts_base_url(self) -> str:
        mapping = {
            "com": "https://accounts.zoho.com",
            "in": "https://accounts.zoho.in",
            "eu": "https://accounts.zoho.eu",
            "com.au": "https://accounts.zoho.com.au",
            "jp": "https://accounts.zoho.jp",
        }
        return mapping.get(self.zoho_region.lower(), "https://accounts.zoho.com")

    @property
    def zoho_people_base_url(self) -> str:
        mapping = {
            "com": "https://people.zoho.com/people/api",
            "in": "https://people.zoho.in/people/api",
            "eu": "https://people.zoho.eu/people/api",
            "com.au": "https://people.zoho.com.au/people/api",
            "jp": "https://people.zoho.jp/people/api",
        }
        return mapping.get(self.zoho_region.lower(), "https://people.zoho.com/people/api")


@lru_cache
def get_settings() -> Settings:
    return Settings()
