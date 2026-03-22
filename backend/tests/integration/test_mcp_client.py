import logging

import pytest

from app.core.config import Settings
from app.core.exceptions import ToolExecutionError
from app.tools.mcp_client import (
    MCPClient,
    StdioMCPTransport,
    StreamableHttpMCPTransport,
    build_mcp_env,
    create_mcp_transport,
    normalize_call_tool_result,
)


class SuccessTransport:
    async def call_tool(self, tool_name: str, arguments: dict) -> dict:
        return {"tool_name": tool_name, "arguments": arguments}


class FailingTransport:
    async def call_tool(self, tool_name: str, arguments: dict) -> dict:
        raise RuntimeError("boom")


class FakeTextContent:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeToolResult:
    def __init__(self, *, is_error: bool = False, structured_content=None, content=None) -> None:
        self.isError = is_error
        self.structuredContent = structured_content
        self.content = content or []


@pytest.mark.asyncio
async def test_mcp_client_returns_transport_response() -> None:
    client = MCPClient(SuccessTransport())
    response = await client.call_tool("poi_search", {"city": "北京"})
    assert response["tool_name"] == "poi_search"


@pytest.mark.asyncio
async def test_mcp_client_wraps_transport_errors() -> None:
    client = MCPClient(FailingTransport())
    with pytest.raises(ToolExecutionError):
        await client.call_tool("poi_search", {"city": "北京"})


@pytest.mark.asyncio
async def test_mcp_client_logs_trace_id_and_tool_calls(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="tripagent")
    client = MCPClient(SuccessTransport())

    await client.call_tool("poi_search", {"city": "北京"}, trace_id="trace-123")

    start_logs = [record.message for record in caplog.records if "mcp.call.start" in record.message]
    success_logs = [record.message for record in caplog.records if "mcp.call.success" in record.message]

    assert any("trace_id=trace-123" in message and "tool=poi_search" in message for message in start_logs)
    assert any("trace_id=trace-123" in message and "tool=poi_search" in message for message in success_logs)


def test_create_mcp_transport_returns_stdio_transport() -> None:
    settings = Settings.model_validate(
        {
            "amap_mcp_transport": "stdio",
            "amap_mcp_command": "uvx",
            "amap_mcp_args": ["amap-mcp-server"],
        }
    )
    transport = create_mcp_transport(settings)
    assert isinstance(transport, StdioMCPTransport)


def test_create_mcp_transport_returns_http_transport() -> None:
    settings = Settings.model_validate(
        {
            "amap_mcp_transport": "streamable_http",
            "amap_mcp_server_url": "http://127.0.0.1:8001/mcp",
        }
    )
    transport = create_mcp_transport(settings)
    assert isinstance(transport, StreamableHttpMCPTransport)


def test_build_mcp_env_injects_api_key() -> None:
    settings = Settings.model_validate(
        {
            "amap_api_key": "test-key",
            "amap_mcp_key_env_name": "AMAP_API_KEY",
            "amap_mcp_env": {"FOO": "bar"},
        }
    )
    env = build_mcp_env(settings)
    assert env["AMAP_API_KEY"] == "test-key"
    assert env["FOO"] == "bar"


def test_normalize_call_tool_result_prefers_structured_content() -> None:
    result = FakeToolResult(structured_content={"items": [{"name": "故宫"}]})
    normalized = normalize_call_tool_result(tool_name="poi_search", result=result)
    assert normalized == {"items": [{"name": "故宫"}]}


def test_normalize_call_tool_result_parses_json_text() -> None:
    result = FakeToolResult(content=[FakeTextContent('{"items":[{"name":"故宫"}]}')])
    normalized = normalize_call_tool_result(tool_name="poi_search", result=result)
    assert normalized == {"items": [{"name": "故宫"}]}
