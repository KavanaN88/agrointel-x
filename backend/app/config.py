from functools import lru_cache

from urllib.parse import quote

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Environment: "development" (default) or "production". Production refuses unsafe defaults at startup.
    app_env: str = "development"
    log_format: str = "text"             # "text" or "json" (use json on AWS so CloudWatch can parse fields)

    # Database
    database_url: str = "postgresql://agriagent:agriagent@localhost:5432/agriagent"

    # Alternative to DATABASE_URL for AWS: the host/user/name are plain settings and the password is injected from
    # Secrets Manager as DB_PASSWORD, so no password is ever written into a URL in configuration files.
    db_host: str = ""
    db_port: int = 5432
    db_name: str = "agriagent"
    db_user: str = ""
    db_password: str = ""
    db_sslmode: str = "require"

    # Auth
    jwt_secret: str = "change-me-in-.env-use-a-long-random-string"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    login_max_failures: int = 5
    login_lock_minutes: int = 15
    dev_return_reset_code: bool = True   # returns the reset code in the API response; turn off in production

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Copernicus Data Space Ecosystem (Sentinel Hub Process API). Create an OAuth client at
    # https://shapps.dataspace.copernicus.eu/dashboard/ and put the id and secret here.
    cdse_client_id: str = ""
    cdse_client_secret: str = ""
    stac_url: str = "https://stac.dataspace.copernicus.eu/v1"
    process_url: str = "https://sh.dataspace.copernicus.eu/api/v1/process"
    token_url: str = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
    satellite_provider: str = "auto"        # auto | earth_search | cdse | none
    earth_search_url: str = "https://earth-search.aws.element84.com/v1"
    search_days: int = 30
    max_scene_cloud: float = 70.0        # skip scenes cloudier than this (percent, scene level)
    max_farm_cloud: float = 0.30         # farm-level cloud fraction above which an image is unusable

    # Artifact storage. "database" keeps images in PostgreSQL bytea columns (original behaviour, no extra setup).
    # "local" writes files under local_storage_dir. "s3" uses a private S3 bucket (credentials come from the IAM role
    # or the standard AWS environment; never from the frontend).
    storage_backend: str = "database"
    local_storage_dir: str = "./storage"
    aws_region: str = ""
    s3_bucket_name: str = ""
    s3_endpoint_url: str = ""            # only for S3-compatible emulators such as MinIO
    s3_presign_seconds: int = 300
    max_artifact_mb: int = 64

    # Job queue. "database" = PostgreSQL polling (default). "sqs" = also publish each job to Amazon SQS; PostgreSQL
    # stays the source of truth for job state and a reconciler recovers jobs whose message was lost.
    queue_backend: str = "database"
    sqs_queue_url: str = ""
    sqs_wait_seconds: int = 10
    sqs_visibility_seconds: int = 900

    # AI soil analysis (photo + laboratory report). Limits are enforced on the server whatever the frontend does.
    soil_image_max_mb: int = 8
    soil_report_max_mb: int = 12
    soil_report_max_pages: int = 6
    soil_analysis_retention_days: int = 7       # unconfirmed analyses (and any kept upload) are deleted after this many days
    soil_ocr_engine: str = "auto"               # auto | tesseract | none
    soil_ocr_min_confidence: float = 60.0       # OCR word confidence (0-100) below which a value must be reviewed by the farmer
    tesseract_cmd: str = ""                     # full path to tesseract.exe on Windows if it is not on PATH
    soil_model_dir: str = ""                    # directory with a validated soil-type model + manifest.json (none is shipped)

    # Synthetic demo data (clearly labelled "synthetic" everywhere). Turn off in production.
    allow_synthetic: bool = True

    # Weather
    weather_enabled: bool = True

    # Scheduler (continuous monitoring)
    scheduler_enabled: bool = True
    monitor_interval_minutes: int = 360

    # Optional email (SMTP). Leave smtp_host empty to record email as "not_configured".
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "AGROINTEL-X <no-reply@example.com>"

    # Job queue / worker
    # Who may open Technical monitoring (agent runs, internal results, error text). Comma separated roles. Set to "admin" to restrict it.
    tech_monitor_roles: str = "farmer,researcher,admin"
    worker_enabled: bool = True
    # ---- Cloud Control Center (local-first). Sensitive values stay in the environment, never in the browser.
    backup_dir: str = "./backups"           # where backup archives are written (mount an external drive here or export to one)
    backup_keep: int = 7                    # scheduled backups kept; older scheduled ones are removed. Manual backups are never auto-deleted
    backup_schedule: str = "manual"         # manual | daily | weekly | monthly (can also be changed in the Cloud page)
    max_upload_mb: int = 25
    storage_quota_mb: int = 1024            # per-user quota for managed files
    cloud_admin_roles: str = "admin"        # who may use infrastructure pages (backup, restore, database, settings)
    bootstrap_admin_email: str = ""         # this account is promoted to admin at start-up (local development convenience)
    pg_bin_dir: str = ""                    # folder with pg_dump / pg_restore if they are not on PATH (e.g. C:\Program Files\PostgreSQL\18\bin)
    worker_concurrency: int = 2
    job_max_attempts: int = 3
    job_stale_minutes: int = 10

    # Soil (ISRIC SoilGrids, modelled data)
    soilgrids_enabled: bool = True
    soilgrids_url: str = "https://rest.isric.org/soilgrids/v2.0/properties/query"

    # Optional LLM used only to rephrase answers in simpler words. Empty key = deterministic answers only.
    llm_api_key: str = ""
    llm_model: str = "claude-sonnet-5-5"
    llm_url: str = "https://api.anthropic.com/v1/messages"
    # AI Assistant (app/ai). Provider is "anthropic" (Messages API) or "openai" (any OpenAI-compatible chat/completions endpoint).
    llm_provider: str = "anthropic"
    llm_vision: bool = False            # set true only if the configured model accepts images
    llm_timeout: float = 45.0
    llm_max_tokens: int = 900
    # Server-side speech-to-text (OpenAI-compatible /audio/transcriptions). Empty = not configured; the browser's own recogniser is the fallback.
    stt_url: str = ""
    stt_api_key: str = ""
    stt_model: str = "whisper-1"
    stt_max_mb: int = 10
    stt_timeout: float = 60.0

    @model_validator(mode="after")
    def _build_database_url(self):
        if self.db_host and self.db_user:
            self.database_url = (f"postgresql://{quote(self.db_user, safe='')}:{quote(self.db_password, safe='')}"
                                 f"@{self.db_host}:{self.db_port}/{self.db_name}?sslmode={self.db_sslmode}")
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    def validate_runtime(self) -> list[str]:
        """Returns actionable configuration problems (messages never contain secret values)."""
        bad: list[str] = []
        if self.storage_backend not in ("database", "local", "s3"):
            bad.append("STORAGE_BACKEND must be database, local or s3")
        if self.storage_backend == "s3" and not self.s3_bucket_name:
            bad.append("STORAGE_BACKEND=s3 needs S3_BUCKET_NAME")
        if self.queue_backend not in ("database", "sqs"):
            bad.append("QUEUE_BACKEND must be database or sqs")
        if self.queue_backend == "sqs" and not self.sqs_queue_url:
            bad.append("QUEUE_BACKEND=sqs needs SQS_QUEUE_URL")
        if self.is_production:
            if self.jwt_secret.startswith("change-me") or len(self.jwt_secret) < 32:
                bad.append("JWT_SECRET must be a random string of at least 32 characters in production")
            if self.dev_return_reset_code:
                bad.append("DEV_RETURN_RESET_CODE must be false in production")
            if self.allow_synthetic:
                bad.append("ALLOW_SYNTHETIC should be false in production (synthetic data is demo only)")
            if "localhost" in self.cors_origins or "127.0.0.1" in self.cors_origins:
                bad.append("CORS_ORIGINS must list the deployed website origin, not localhost, in production")
        return bad

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
