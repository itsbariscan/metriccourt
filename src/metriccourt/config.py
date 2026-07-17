"""Environment-backed settings for MetricCourt."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MetricCourtSettings(BaseSettings):
    """Runtime configuration loaded from environment variables.

    Reads ``METRICCOURT_PG_*``, ``DATAHUB_GMS_URL``, ``DATAHUB_TOKEN``,
    ``OPENAI_API_KEY/BASE_URL/MODEL`` and ``METRICCOURT_NO_LLM``.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
        populate_by_name=True,
        frozen=True,
    )

    pg_host: str = Field(default="localhost", validation_alias="METRICCOURT_PG_HOST")
    pg_port: int = Field(default=5432, validation_alias="METRICCOURT_PG_PORT")
    pg_user: str = Field(default="metriccourt", validation_alias="METRICCOURT_PG_USER")
    pg_password: str | None = Field(default=None, validation_alias="METRICCOURT_PG_PASSWORD")
    pg_db: str = Field(default="metriccourt", validation_alias="METRICCOURT_PG_DB")

    datahub_gms_url: str | None = Field(default=None, validation_alias="DATAHUB_GMS_URL")
    datahub_token: str | None = Field(default=None, validation_alias="DATAHUB_TOKEN")

    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    openai_base_url: str | None = Field(default=None, validation_alias="OPENAI_BASE_URL")
    openai_model: str | None = Field(default=None, validation_alias="OPENAI_MODEL")

    no_llm: bool = Field(default=False, validation_alias="METRICCOURT_NO_LLM")
