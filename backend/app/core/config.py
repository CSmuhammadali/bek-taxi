from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_FRONTEND_DIR = BASE_DIR.parent / "frontend"
INSECURE_DEV_SECRET = "dev-insecure-secret-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "production", "test"] = "development"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+asyncpg://taxi:taxi@localhost:5432/taxi"
    database_null_pool: bool = False

    bot_token: SecretStr = SecretStr("")
    bot_mode: Literal["polling", "webhook", "disabled"] = "polling"
    webhook_base_url: str = ""
    webhook_secret: SecretStr = SecretStr("")
    webapp_url: str = ""

    jwt_secret: SecretStr = SecretStr(INSECURE_DEV_SECRET)
    access_token_ttl_seconds: int = 24 * 3600
    init_data_max_age_seconds: int = 24 * 3600
    dev_auth_enabled: bool = False

    driver_gps_interval_seconds: int = Field(default=7, ge=2, le=60)
    heartbeat_interval_seconds: int = Field(default=15, ge=5, le=120)
    driver_offline_timeout_seconds: int = Field(default=90, ge=20, le=900)
    location_stale_after_seconds: int = Field(default=45, ge=10, le=900)
    min_location_interval_seconds: float = Field(default=2.0, ge=0, le=30)

    nearby_radius_meters: int = Field(default=5000, ge=100, le=50000)
    nearby_refresh_seconds: int = Field(default=7, ge=3, le=60)
    nearby_max_results: int = Field(default=50, ge=1, le=500)

    offer_timeout_seconds: int = Field(default=30, ge=5, le=600)
    ride_search_timeout_seconds: int = Field(default=600, ge=30, le=3600)

    sweeper_enabled: bool = True
    sweeper_interval_seconds: float = Field(default=5.0, ge=0.5, le=60)

    driver_require_approval: bool = False

    # Comma-separated Telegram user ids allowed to use the /stats, /users, /export bot commands.
    admin_telegram_ids: str = ""

    media_dir: Path = BASE_DIR / "media"
    max_photo_bytes: int = 5 * 1024 * 1024

    map_tile_url: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    map_tile_attribution: str = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    map_max_zoom: int = 19
    map_default_lat: float = 41.3111
    map_default_lon: float = 69.2797

    display_timezone: str = "Asia/Tashkent"
    frontend_dir: Path = DEFAULT_FRONTEND_DIR
    cors_origins: list[str] = []

    rate_limit_ride_create_per_minute: int = 6
    rate_limit_nearby_per_minute: int = 30
    rate_limit_auth_per_minute: int = 20

    @property
    def admin_ids(self) -> frozenset[int]:
        return frozenset(int(part) for part in self.admin_telegram_ids.replace(" ", "").split(",") if part.isdigit())

    @model_validator(mode="after")
    def _check_production(self) -> "Settings":
        if self.app_env == "production":
            problems = []
            if self.jwt_secret.get_secret_value() in ("", INSECURE_DEV_SECRET):
                problems.append("JWT_SECRET must be set to a strong random value")
            if not self.bot_token.get_secret_value():
                problems.append("BOT_TOKEN is required")
            if self.dev_auth_enabled:
                problems.append("DEV_AUTH_ENABLED must be false")
            if not self.webapp_url.startswith("https://"):
                problems.append("WEBAPP_URL must be an https:// URL")
            if self.bot_mode == "webhook" and not self.webhook_secret.get_secret_value():
                problems.append("WEBHOOK_SECRET is required in webhook mode")
            if problems:
                raise ValueError("; ".join(problems))
        if self.location_stale_after_seconds >= self.driver_offline_timeout_seconds:
            raise ValueError("LOCATION_STALE_AFTER_SECONDS must be lower than DRIVER_OFFLINE_TIMEOUT_SECONDS")
        return self

    @property
    def dev_auth_allowed(self) -> bool:
        return self.dev_auth_enabled and self.app_env != "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
