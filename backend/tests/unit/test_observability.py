import logging

import pytest

from app.core.config import Settings
from app.core.observability import ObservabilityService


class FakeSpan:
    def __init__(self, name: str, *, input=None, metadata=None) -> None:
        self.name = name
        self.input = input
        self.metadata = metadata or {}
        self.ended_with: dict | None = None
        self.updated_with: dict | None = None

    def end(self, **kwargs):
        self.ended_with = kwargs
        return self

    def update(self, **kwargs):
        self.updated_with = kwargs
        return self


class FakeTrace:
    def __init__(self) -> None:
        self.spans: list[FakeSpan] = []
        self.events: list[dict] = []
        self.generations: list[FakeSpan] = []

    def span(self, **kwargs):
        span = FakeSpan(kwargs["name"], input=kwargs.get("input"), metadata=kwargs.get("metadata"))
        self.spans.append(span)
        return span

    def event(self, **kwargs):
        self.events.append(kwargs)
        return kwargs

    def generation(self, **kwargs):
        generation = FakeSpan(kwargs["name"], input=kwargs.get("input"), metadata=kwargs.get("metadata"))
        self.generations.append(generation)
        return generation


class FakeLangfuseClient:
    def __init__(self) -> None:
        self.traces: dict[str, FakeTrace] = {}

    def trace(self, *, id: str, **kwargs):
        _ = kwargs
        trace = self.traces.get(id)
        if trace is None:
            trace = FakeTrace()
            self.traces[id] = trace
        return trace


def build_service() -> ObservabilityService:
    settings = Settings.model_validate(
        {
            "langfuse_public_key": "pk-test",
            "langfuse_secret_key": "sk-test",
            "langfuse_host": "https://cloud.langfuse.com",
        }
    )
    service = ObservabilityService(settings)
    service._langfuse_client = FakeLangfuseClient()
    return service


@pytest.mark.asyncio
async def test_node_span_and_output_are_written_to_langfuse() -> None:
    service = build_service()

    async with service.node_span(trace_id="trace-1", node_name="planner", payload={"city": "北京"}):
        pass
    service.log_node_output(trace_id="trace-1", node_name="planner", output={"city": "北京", "day_count": 1})

    trace = service._langfuse_client.traces["trace-1"]
    span = trace.spans[0]

    assert span.name == "planner"
    assert span.ended_with is not None
    assert span.ended_with["metadata"]["duration_ms"] >= 0
    assert span.updated_with == {"output": {"city": "北京", "day_count": 1}}
    assert trace.events[0]["name"] == "planner.output"


def test_get_callbacks_falls_back_cleanly_when_langchain_package_missing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    service = build_service()
    caplog.set_level(logging.WARNING, logger="tripagent")

    callbacks = service.get_callbacks()

    assert callbacks == []
    assert any("fallback to direct SDK tracing only" in record.message for record in caplog.records)


def test_mcp_and_llm_observations_attach_to_same_trace() -> None:
    service = build_service()

    mcp_span = service.start_mcp_observation(trace_id="trace-2", tool_name="maps_text_search", arguments={"city": "北京"})
    service.finish_mcp_observation(
        trace_id="trace-2",
        tool_name="maps_text_search",
        span=mcp_span,
        duration_ms=12.5,
        arguments={"city": "北京"},
        response={"pois": [{"name": "故宫"}]},
    )

    llm_generation = service.start_llm_observation(
        trace_id="trace-2",
        node_name="planner",
        model_name="gpt-4o",
        system_prompt="你是规划器",
        user_payload={"city": "北京"},
        output_model="PlanningBrief",
    )
    service.finish_llm_observation(
        trace_id="trace-2",
        node_name="planner",
        generation=llm_generation,
        model_name="gpt-4o",
        output={"city": "北京"},
        metadata={"provider_mode": "fallback_json"},
    )

    trace = service._langfuse_client.traces["trace-2"]
    assert trace.spans[0].name == "mcp:maps_text_search"
    assert trace.generations[0].name == "llm:planner"
