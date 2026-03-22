from __future__ import annotations

from app.api.dependencies import get_llm_factory, get_mcp_client, get_observability, get_settings
from app.core.config import ENV_FILE
from app.core.exceptions import ConfigurationError, LLMExecutionError, ToolExecutionError


def mask_secret(secret: str | None) -> str:
    if not secret:
        return "missing"
    if len(secret) <= 8:
        return "***"
    return f"{secret[:4]}...{secret[-4:]}"


async def run_startup_checks() -> None:
    settings = get_settings()
    observability = get_observability()
    logger = observability.logger

    logger.info(
        "startup.config app=%s env=%s log_level=%s memory_backend=%s mcp_transport=%s langfuse_enabled=%s env_file=%s env_exists=%s",
        settings.app_name,
        settings.app_env,
        settings.log_level,
        settings.memory_backend,
        settings.amap_mcp_transport,
        bool(settings.langfuse_public_key and settings.langfuse_secret_key),
        ENV_FILE,
        ENV_FILE.exists(),
    )
    logger.info(
        "startup.openai configured=%s base_url=%s planner=%s executor=%s composer=%s repair=%s timeout=%ss api_key=%s",
        bool(settings.openai_api_key),
        settings.openai_base_url or "default",
        settings.planner_model,
        settings.executor_model,
        settings.composer_model,
        settings.repair_model,
        settings.openai_request_timeout_seconds,
        mask_secret(settings.openai_api_key),
    )
    logger.info(
        "startup.amap configured=%s transport=%s server_url=%s command=%s key_env=%s api_key=%s",
        bool(settings.amap_api_key),
        settings.amap_mcp_transport,
        settings.amap_mcp_server_url or "",
        settings.amap_mcp_command or "",
        settings.amap_mcp_key_env_name,
        mask_secret(settings.amap_api_key),
    )

    llm_factory = get_llm_factory()
    for role in ("planner", "executor", "composer", "repair"):
        try:
            llm_factory.create(role)
        except ConfigurationError as exc:
            logger.warning("startup.llm.init.skip role=%s reason=%s", role, exc.message)
            if settings.startup_probe_fail_fast:
                raise

    if not settings.startup_probe_enabled:
        logger.info("startup.probe.skip enabled=false")
        return

    await _probe_openai(llm_factory=llm_factory, fail_fast=settings.startup_probe_fail_fast)
    await _probe_amap_mcp(fail_fast=settings.startup_probe_fail_fast)


async def _probe_openai(*, llm_factory, fail_fast: bool) -> None:
    logger = get_observability().logger
    try:
        result = await llm_factory.probe("planner")
        logger.info(
            "startup.llm.probe.success role=%s model=%s method=%s",
            result["role"],
            result["model"],
            result["probe_method"],
        )
    except ConfigurationError as exc:
        logger.warning("startup.llm.probe.skip reason=%s", exc.message)
        if fail_fast:
            raise
    except LLMExecutionError as exc:
        logger.error("startup.llm.probe.failed details=%s", exc.details)
        if fail_fast:
            raise


async def _probe_amap_mcp(*, fail_fast: bool) -> None:
    logger = get_observability().logger
    try:
        result = await get_mcp_client().probe()
        if result["status"] == "disabled":
            logger.warning("startup.mcp.probe.skip transport=disabled")
            return
        logger.info(
            "startup.mcp.probe.success transport=%s tool_count=%s tools=%s",
            result["transport"],
            result["tool_count"],
            result["tools"],
        )
    except ConfigurationError as exc:
        logger.warning("startup.mcp.probe.skip reason=%s", exc.message)
        if fail_fast:
            raise
    except ToolExecutionError as exc:
        logger.error("startup.mcp.probe.failed details=%s", exc.details)
        if fail_fast:
            raise
