"""Application settings loaded from environment variables."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env.local",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        env_ignore_empty=True,
    )

    # App
    app_env: str = "development"
    log_level: str = "DEBUG"
    api_port: int = 8000
    cors_origins: str = "http://localhost:3000"

    # Database
    database_url: str = "postgresql+asyncpg://hallucin8:hallucin8@localhost:5432/hallucin8"
    database_url_sync: str = "postgresql+psycopg2://hallucin8:hallucin8@localhost:5432/hallucin8"

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # Qdrant
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""

    # Neo4j
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "hallucin8pass"

    # Kafka / Redpanda
    kafka_bootstrap_servers: str = "localhost:9092"

    # LLM probing
    openai_api_key: str = ""
    gemini_api_key: str = ""
    anthropic_api_key: str = ""

    # Cost cap
    max_daily_spend_usd: float = 5.00

    # Auth
    jwt_secret: str = "change-me-in-production"

    # Resend email delivery (Sprint 8)
    resend_api_key: str = ""
    resend_from_email: str = "reports@hallucin8.io"

    # Slack alerts (Sprint 8) — org-level default; per-webhook URLs override this
    slack_webhook_url: str = ""

    # Alert rule cooldown: minimum minutes between two firings of the same rule
    alert_rule_cooldown_minutes: int = 60

    # Sentry DSN (Sprint 9) — leave empty to disable Sentry
    sentry_dsn: str = ""
    sentry_traces_sample_rate: float = 0.1

    # Tiered probing (Sprint 9)
    # probe_daily_model:  LLM used for daily scans  (cheaper/faster)
    # probe_weekly_model: LLM used for full weekly scan (higher quality)
    # Both accept a comma-separated list. The weekly scan runs daily + weekly models.
    # Models without an API key are skipped and reported in the scan result.
    probe_daily_model: str = "gpt-6-luna"
    probe_weekly_model: str = "gemini-3.8-flash,claude-haiku-5-5"
    # Model that checks answers against the brand's facts. "none" = keyword rules only.
    judge_model: str = "gpt-6-luna"
    # Times each question is asked per scan. Answers vary, so one is not a measurement.
    probe_samples: int = Field(default=3, ge=1, le=20)
    # Also ask with web search in the weekly scan (stores the cited pages).
    probe_weekly_search: bool = True
    # Cap per organization and UTC day, for answers plus verification.
    max_daily_probe_cost_usd: float = 2.00
    # RFC 3161 timestamp authority for incident files. Empty = no external timestamp.
    # When set, only a SHA-256 hash is sent to it.
    tsa_url: str = ""

    # GCS bucket for daily backups (Sprint 9)
    gcs_backup_bucket: str = ""
    gcs_backup_prefix: str = "hallucin8/backups"

    # Sprint 10 — Beta Launch
    # Internal admin panel secret — set to a strong random value in prod
    admin_secret: str = "change-me-admin-secret"
    # PostHog project API key
    posthog_api_key: str = ""
    # GitHub token for automatic issue reporting from error boundary
    github_issue_token: str = ""
    # Intercom app ID
    intercom_app_id: str = ""

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse cors_origins — accepts comma-separated URLs or a JSON array string."""
        import json as _json

        v = self.cors_origins.strip()
        if not v:
            return ["http://localhost:3000"]
        try:
            parsed = _json.loads(v)
            if isinstance(parsed, list):
                return [o.strip() for o in parsed if o.strip()]
        except _json.JSONDecodeError:
            pass
        return [o.strip() for o in v.split(",") if o.strip()]

    def probe_models(self, weekly: bool) -> list[str]:
        """Models for a scan, without duplicates and with retired names replaced."""
        from ml.llm.client import current_model

        names = self.probe_daily_model + ("," + self.probe_weekly_model if weekly else "")
        return list(dict.fromkeys(current_model(n.strip()) for n in names.split(",") if n.strip()))

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
