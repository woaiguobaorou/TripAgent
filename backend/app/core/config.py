from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BASE_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "TripAgent Backend"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    default_user_id: str = "anonymous"
    startup_probe_enabled: bool = True
    startup_probe_fail_fast: bool = False

    openai_api_key: str | None = None
    openai_base_url: str | None = None
    openai_request_timeout_seconds: float = 60
    planner_model: str = "gpt-4o"
    executor_model: str = "gpt-4o-mini"
    composer_model: str = "gpt-4o"
    repair_model: str = "gpt-4o"

    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    memory_backend: Literal["json", "postgres"] = "json"
    memory_json_path: Path = Field(default_factory=lambda: BASE_DIR / "data" / "memory" / "profiles.json")

    # 高德 MCP 配置：Phase 1 默认路径只使用 disabled / stdio / streamable_http，
    # sse 仅保留为开发扩展能力，不纳入默认验收路径。
    amap_api_key: str | None = None
    amap_mcp_transport: Literal["disabled", "stdio", "streamable_http", "sse"] = "disabled"
    amap_mcp_command: str | None = None
    amap_mcp_args: list[str] = Field(default_factory=list)
    amap_mcp_key_env_name: str = "AMAP_MAPS_API_KEY"
    amap_mcp_env: dict[str, str] = Field(default_factory=dict)
    amap_mcp_server_url: str | None = None
    amap_mcp_http_headers: dict[str, str] = Field(default_factory=dict)
    amap_mcp_timeout_seconds: float = 20

    @field_validator(
        "openai_base_url",
        "langfuse_public_key",
        "langfuse_secret_key",
        "amap_api_key",
        "amap_mcp_command",
        "amap_mcp_server_url",
        mode="before",
    )
    @classmethod
    def empty_string_to_none(cls, value: object) -> object:
        if value == "":
            return None
        return value

    @field_validator("memory_json_path", mode="before")
    @classmethod
    def empty_memory_path_to_default(cls, value: object) -> object:
        if value in ("", None):
            return BASE_DIR / "data" / "memory" / "profiles.json"
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
