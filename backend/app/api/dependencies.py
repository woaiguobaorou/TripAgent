from __future__ import annotations

from functools import lru_cache

from fastapi import Header

from app.core.config import Settings, get_settings
from app.core.llm import LLMClientFactory
from app.core.observability import ObservabilityService
from app.graph.builder import TripPlanningWorkflow, WorkflowDependencies
from app.memory.backends.json_backend import JsonMemoryBackend
from app.memory.backends.pg_backend import PostgresMemoryBackend
from app.memory.profile_memory import ProfileMemoryService
from app.tools.amap_adapter import AmapToolAdapter
from app.tools.mcp_client import MCPClient, create_mcp_transport


@lru_cache
def get_observability() -> ObservabilityService:
    return ObservabilityService(get_settings())


@lru_cache
def get_memory_store():
    settings = get_settings()
    if settings.memory_backend == "postgres":
        return PostgresMemoryBackend()
    return JsonMemoryBackend(settings.memory_json_path)


@lru_cache
def get_memory_service() -> ProfileMemoryService:
    return ProfileMemoryService(get_memory_store())


@lru_cache
def get_llm_factory() -> LLMClientFactory:
    return LLMClientFactory(get_settings(), observability=get_observability())


@lru_cache
def get_mcp_client() -> MCPClient:
    settings = get_settings()
    return MCPClient(create_mcp_transport(settings), observability=get_observability())


@lru_cache
def get_amap_adapter() -> AmapToolAdapter:
    return AmapToolAdapter(get_mcp_client())


@lru_cache
def get_trip_workflow() -> TripPlanningWorkflow:
    dependencies = WorkflowDependencies(
        llm_factory=get_llm_factory(),
        amap_adapter=get_amap_adapter(),
        memory_service=get_memory_service(),
        observability=get_observability(),
    )
    return TripPlanningWorkflow(dependencies)


def get_user_id(x_user_id: str | None = Header(default=None, alias="X-User-Id")) -> str:
    settings: Settings = get_settings()
    return x_user_id or settings.default_user_id
