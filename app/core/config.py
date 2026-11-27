from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_name: str = "QuinuAlert - Recepcion de Mildiu"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://quinualert:quinualert@localhost/quinualert"
    database_pool_size: int = Field(10, ge=1, le=100)
    database_max_overflow: int = Field(20, ge=0, le=200)
    database_pool_timeout_seconds: int = Field(30, ge=1, le=300)
    database_connect_timeout_seconds: int = Field(10, ge=1, le=60)
    database_statement_timeout_ms: int = Field(30_000, ge=1_000, le=600_000)
    redis_url: str = "redis://localhost:6379/0"

    mildiu_storage_path: Path = Path("./var/almacenamiento/mildiu")
    mildiu_temp_storage_path: Path = Path("./var/temporal/mildiu")
    mildiu_hmac_signature_version: str = "QA-HMAC-SHA256-V1"
    mildiu_timestamp_tolerance_seconds: int = Field(300, ge=30, le=3600)
    mildiu_nonce_ttl_seconds: int = Field(720, ge=600, le=86400)
    mildiu_max_file_size_bytes: int = Field(50 * 1024 * 1024, ge=1024)
    mildiu_max_session_size_bytes: int = Field(512 * 1024 * 1024, ge=1024)
    mildiu_max_files_per_session: int = Field(100, ge=1, le=1000)
    mildiu_max_representative_images: int = Field(15, ge=1, le=100)
    mildiu_rate_limit: int = Field(120, ge=1)
    mildiu_incomplete_session_ttl: int = Field(7 * 24 * 3600, ge=3600)
    mildiu_allowed_file_types: Annotated[tuple[str, ...], NoDecode] = (
        "image/jpeg",
        "image/png",
        "application/json",
        "application/geo+json",
        "application/vnd.google-earth.kml+xml",
        "application/vnd.google-earth.kmz",
    )
    mildiu_geospatial_tolerance_meters: float = Field(5.0, ge=0, le=1000)
    mildiu_geospatial_validation_policy: str = "WARN"
    mildiu_display_timezone: str = "America/Lima"
    mildiu_credentials_master_key: SecretStr | None = None
    mildiu_admin_token: SecretStr | None = None

    @field_validator("mildiu_allowed_file_types", mode="before")
    @classmethod
    def parse_mime_types(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(part.strip().lower() for part in value.split(",") if part.strip())
        return value

    @field_validator("mildiu_geospatial_validation_policy")
    @classmethod
    def validate_policy(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"WARN", "REJECT"}:
            raise ValueError("La politica geoespacial debe ser WARN o REJECT")
        return normalized

    @field_validator("database_url")
    @classmethod
    def require_postgresql_psycopg(cls, value: str) -> str:
        if not value.startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL debe utilizar postgresql+psycopg://")
        return value

    @model_validator(mode="after")
    def reject_development_credentials_in_production(self) -> "Settings":
        if self.environment.lower() in {"production", "prod"} and (
            "quinualert:quinualert@" in self.database_url or "change-me" in self.database_url
        ):
            raise ValueError("No se permiten credenciales PostgreSQL de ejemplo en produccion")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
