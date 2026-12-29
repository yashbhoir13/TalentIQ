from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class ModelVersion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("model_name", "version_tag", name="uq_model_name_version"),
        Index("ix_model_versions_scope", "data_scope", "is_active"),
    )

    organization_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(80), nullable=False)
    version_tag: Mapped[str] = mapped_column(String(64), nullable=False)
    data_scope: Mapped[str] = mapped_column(
        String(40), default="public_historical", nullable=False
    )  # public_historical | organization_authorized
    dataset_label: Mapped[str] = mapped_column(String(200), nullable=False)
    training_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    feature_list_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    excluded_protected_features_json: Mapped[list[str]] = mapped_column(
        JSON, default=list, nullable=False
    )
    artifact_path: Mapped[Optional[str]] = mapped_column(String(300))
    validation_strategy: Mapped[str] = mapped_column(String(120), nullable=False)
    limitations_notes: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ModelEvaluation(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "model_evaluations"
    __table_args__ = (
        Index("ix_model_eval_version", "model_version_id"),
    )

    model_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("model_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    algorithm: Mapped[str] = mapped_column(String(80), nullable=False)
    precision: Mapped[float] = mapped_column(Float, nullable=False)
    recall: Mapped[float] = mapped_column(Float, nullable=False)
    f1_score: Mapped[float] = mapped_column(Float, nullable=False)
    roc_auc: Mapped[float] = mapped_column(Float, nullable=False)
    pr_auc: Mapped[float] = mapped_column(Float, nullable=False)
    brier_score: Mapped[Optional[float]] = mapped_column(Float)
    confusion_matrix_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    calibration_curve_json: Mapped[Optional[list[dict[str, float]]]] = mapped_column(JSON)
    feature_importances_json: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(JSON)
    class_distribution_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AttritionPrediction(Base, UUIDPrimaryKeyMixin):
    """Aggregate / governed attrition risk indicators — never automated employment decisions."""

    __tablename__ = "attrition_predictions"
    __table_args__ = (
        Index("ix_attr_pred_org_group", "organization_id", "aggregation_level", "group_key"),
    )

    organization_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    model_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("model_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_scope: Mapped[str] = mapped_column(
        String(40), default="public_historical", nullable=False
    )
    aggregation_level: Mapped[str] = mapped_column(
        String(64), default="department", nullable=False
    )  # department | job_role | tenure_band
    group_key: Mapped[str] = mapped_column(String(160), nullable=False)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_risk_score: Mapped[float] = mapped_column(Float, nullable=False)
    risk_band: Mapped[str] = mapped_column(String(32), nullable=False)  # low, moderate, elevated
    data_coverage_pct: Mapped[float] = mapped_column(Float, nullable=False)
    top_factors_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class WorkforceForecast(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "workforce_forecasts"
    __table_args__ = (
        Index("ix_forecasts_org_metric", "organization_id", "metric_name", "forecast_period"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    metric_name: Mapped[str] = mapped_column(
        String(80), nullable=False
    )  # headcount, attrition_count, hiring_demand, workforce_cost
    department_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("departments.id", ondelete="SET NULL")
    )
    model_name: Mapped[str] = mapped_column(
        String(80), nullable=False
    )  # moving_average, exponential_smoothing, arima, linear_regression
    data_cutoff_date: Mapped[date] = mapped_column(Date, nullable=False)
    forecast_period: Mapped[date] = mapped_column(Date, nullable=False)
    predicted_value: Mapped[float] = mapped_column(Float, nullable=False)
    lower_bound: Mapped[float] = mapped_column(Float, nullable=False)
    upper_bound: Mapped[float] = mapped_column(Float, nullable=False)
    mae: Mapped[Optional[float]] = mapped_column(Float)
    rmse: Mapped[Optional[float]] = mapped_column(Float)
    assumptions: Mapped[Optional[str]] = mapped_column(Text)


class ProviderConnection(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "provider_connections"
    __table_args__ = (
        UniqueConstraint("organization_id", "provider", name="uq_provider_org_name"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # zoho_people, greenhouse_v3, bls_api
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="disconnected", nullable=False
    )  # connected, disconnected, error, token_expired
    region: Mapped[Optional[str]] = mapped_column(String(32))
    base_url: Mapped[Optional[str]] = mapped_column(String(255))
    scopes_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    # All secrets encrypted with Fernet at rest
    client_id_encrypted: Mapped[Optional[str]] = mapped_column(Text)
    client_secret_encrypted: Mapped[Optional[str]] = mapped_column(Text)
    access_token_encrypted: Mapped[Optional[str]] = mapped_column(Text)
    refresh_token_encrypted: Mapped[Optional[str]] = mapped_column(Text)
    token_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    sync_interval_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    last_error_message: Mapped[Optional[str]] = mapped_column(Text)
    last_connected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class IngestionLog(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "ingestion_logs"
    __table_args__ = (
        Index("ix_ingestion_org_provider_ts", "organization_id", "provider", "started_at"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_connection_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("provider_connections.id", ondelete="SET NULL")
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="running", nullable=False
    )  # running, success, partial, failed, rate_limited
    records_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_inserted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    http_status: Mapped[Optional[int]] = mapped_column(Integer)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    cursor_checkpoint: Mapped[Optional[str]] = mapped_column(String(255))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class DataSyncStatus(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "data_sync_status"
    __table_args__ = (
        UniqueConstraint("organization_id", "provider", "entity_type", name="uq_sync_org_prov_ent"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    last_successful_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    incremental_cursor: Mapped[Optional[str]] = mapped_column(String(255))
    modified_since_ms: Mapped[Optional[int]] = mapped_column(BigInteger)
    total_records_synced: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sync_status: Mapped[str] = mapped_column(
        String(32), default="never_run", nullable=False
    )  # never_run, syncing, healthy, stale, error
    last_error: Mapped[Optional[str]] = mapped_column(Text)


class LabourMarketBenchmark(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """External official public labour-market statistics (strictly separated from org HR data)."""

    __tablename__ = "labour_market_benchmarks"
    __table_args__ = (
        UniqueConstraint(
            "source_agency", "series_id", "period_year", "period_code", name="uq_benchmark_series_period"
        ),
        Index("ix_benchmark_agency_series", "source_agency", "series_id"),
    )

    source_agency: Mapped[str] = mapped_column(String(80), nullable=False)  # BLS, MoSPI_PLFS
    country_code: Mapped[str] = mapped_column(String(8), nullable=False)  # US, IN
    series_id: Mapped[str] = mapped_column(String(64), nullable=False)
    series_label: Mapped[str] = mapped_column(String(200), nullable=False)
    period_year: Mapped[int] = mapped_column(Integer, nullable=False)
    period_code: Mapped[str] = mapped_column(String(16), nullable=False)  # M01..M12, Q01..Q04, A01
    period_label: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(32), default="percent", nullable=False)
    release_note: Mapped[Optional[str]] = mapped_column(String(255))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
