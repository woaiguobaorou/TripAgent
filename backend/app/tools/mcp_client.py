from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.core.exceptions import ConfigurationError, ToolExecutionError
from app.core.observability import ObservabilityService, summarize_for_logging


class MCPTransport(Protocol):
    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        ...

    async def probe(self) -> dict[str, Any]:
        ...


class DisabledMCPTransport:
    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        raise ConfigurationError("MCP transport is not configured.")

    async def probe(self) -> dict[str, Any]:
        return {"status": "disabled", "transport": "disabled", "tool_count": 0, "tools": []}


class StdioMCPTransport:
    def __init__(
        self,
        *,
        command: str,
        args: list[str],
        env: dict[str, str],
    ) -> None:
        self._command = command
        self._args = args
        self._env = env

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        server_params = StdioServerParameters(
            command=self._command,
            args=self._args,
            env=self._env,
        )
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)
        return normalize_call_tool_result(tool_name=tool_name, result=result)

    async def probe(self) -> dict[str, Any]:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        server_params = StdioServerParameters(
            command=self._command,
            args=self._args,
            env=self._env,
        )
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools_result = await session.list_tools()
        tool_names = [tool.name for tool in tools_result.tools]
        return {
            "status": "ok",
            "transport": "stdio",
            "tool_count": len(tool_names),
            "tools": tool_names,
        }


class StreamableHttpMCPTransport:
    def __init__(
        self,
        *,
        server_url: str,
        headers: dict[str, str],
        timeout_seconds: float,
    ) -> None:
        self._server_url = server_url
        self._headers = headers
        self._timeout_seconds = timeout_seconds

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with httpx.AsyncClient(
            headers=self._headers,
            timeout=self._timeout_seconds,
            follow_redirects=True,
        ) as http_client:
            async with streamable_http_client(self._server_url, http_client=http_client) as (
                read_stream,
                write_stream,
                _,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    result = await session.call_tool(tool_name, arguments)
        return normalize_call_tool_result(tool_name=tool_name, result=result)

    async def probe(self) -> dict[str, Any]:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with httpx.AsyncClient(
            headers=self._headers,
            timeout=self._timeout_seconds,
            follow_redirects=True,
        ) as http_client:
            async with streamable_http_client(self._server_url, http_client=http_client) as (
                read_stream,
                write_stream,
                _,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    tools_result = await session.list_tools()
        tool_names = [tool.name for tool in tools_result.tools]
        return {
            "status": "ok",
            "transport": "streamable_http",
            "tool_count": len(tool_names),
            "tools": tool_names,
        }


class SSEMCPTransport:
    def __init__(
        self,
        *,
        server_url: str,
        timeout_seconds: float,
    ) -> None:
        self._server_url = server_url
        self._timeout_seconds = timeout_seconds

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        from mcp import ClientSession
        from mcp.client.sse import sse_client

        async with sse_client(self._server_url, timeout=self._timeout_seconds) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)
        return normalize_call_tool_result(tool_name=tool_name, result=result)

    async def probe(self) -> dict[str, Any]:
        from mcp import ClientSession
        from mcp.client.sse import sse_client

        async with sse_client(self._server_url, timeout=self._timeout_seconds) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools_result = await session.list_tools()
        tool_names = [tool.name for tool in tools_result.tools]
        return {
            "status": "ok",
            "transport": "sse",
            "tool_count": len(tool_names),
            "tools": tool_names,
        }


class MCPClient:
    def __init__(
        self,
        transport: MCPTransport | None = None,
        observability: ObservabilityService | None = None,
    ) -> None:
        self._transport = transport or DisabledMCPTransport()
        self._observability = observability
        self._logger = logging.getLogger("tripagent")

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        started_at = time.perf_counter()
        self._logger.info(
            "mcp.call.start trace_id=%s tool=%s arguments=%s",
            trace_id or "-",
            tool_name,
            summarize_for_logging(arguments),
        )
        observation = None
        if self._observability is not None:
            observation = self._observability.start_mcp_observation(
                trace_id=trace_id,
                tool_name=tool_name,
                arguments=arguments,
            )
        try:
            result = await self._transport.call_tool(tool_name, arguments)
        except ConfigurationError:
            raise
        except Exception as exc:
            duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
            self._logger.error(
                "mcp.call.error trace_id=%s tool=%s duration_ms=%s error=%s",
                trace_id or "-",
                tool_name,
                duration_ms,
                str(exc),
            )
            if self._observability is not None:
                self._observability.finish_mcp_observation(
                    trace_id=trace_id,
                    tool_name=tool_name,
                    span=observation,
                    duration_ms=duration_ms,
                    arguments=arguments,
                    error=exc,
                )
            raise ToolExecutionError(
                f"MCP tool call failed: {tool_name}",
                details={"tool_name": tool_name, "error": str(exc)},
            ) from exc
        duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
        self._logger.info(
            "mcp.call.success trace_id=%s tool=%s duration_ms=%s response=%s",
            trace_id or "-",
            tool_name,
            duration_ms,
            summarize_for_logging(result),
        )
        if self._observability is not None:
            self._observability.finish_mcp_observation(
                trace_id=trace_id,
                tool_name=tool_name,
                span=observation,
                duration_ms=duration_ms,
                arguments=arguments,
                response=result,
            )
        return result

    async def probe(self) -> dict[str, Any]:
        try:
            return await self._transport.probe()
        except ConfigurationError:
            raise
        except Exception as exc:
            raise ToolExecutionError(
                "MCP connectivity probe failed.",
                details={"error": str(exc)},
            ) from exc


def create_mcp_transport(settings: Settings) -> MCPTransport:
    if settings.amap_mcp_transport == "disabled":
        return DisabledMCPTransport()

    if settings.amap_mcp_transport == "stdio":
        command = settings.amap_mcp_command or "uvx"
        args = settings.amap_mcp_args or ["amap-mcp-server"]
        env = build_mcp_env(settings)
        return StdioMCPTransport(
            command=command,
            args=args,
            env=env,
        )

    if settings.amap_mcp_transport == "streamable_http":
        if not settings.amap_mcp_server_url:
            raise ConfigurationError("AMAP_MCP_SERVER_URL is required when AMAP_MCP_TRANSPORT=streamable_http.")
        return StreamableHttpMCPTransport(
            server_url=settings.amap_mcp_server_url,
            headers=settings.amap_mcp_http_headers,
            timeout_seconds=settings.amap_mcp_timeout_seconds,
        )

    if settings.amap_mcp_transport == "sse":
        server_url = settings.amap_mcp_server_url
        if not server_url:
            if not settings.amap_api_key:
                raise ConfigurationError("AMAP_API_KEY is required when AMAP_MCP_TRANSPORT=sse and no server URL is configured.")
            server_url = f"https://mcp.amap.com/sse?key={settings.amap_api_key}"
        return SSEMCPTransport(
            server_url=server_url,
            timeout_seconds=settings.amap_mcp_timeout_seconds,
        )

    raise ConfigurationError(f"Unsupported MCP transport: {settings.amap_mcp_transport}")


def build_mcp_env(settings: Settings) -> dict[str, str]:
    env = dict(os.environ)
    env.update(settings.amap_mcp_env)
    if settings.amap_api_key:
        # 同时注入两套常见变量名，兼容不同的高德 MCP Server 实现。
        env["AMAP_API_KEY"] = settings.amap_api_key
        env["AMAP_MAPS_API_KEY"] = settings.amap_api_key
        env[settings.amap_mcp_key_env_name] = settings.amap_api_key
    return env


def normalize_call_tool_result(*, tool_name: str, result: Any) -> dict[str, Any]:
    if getattr(result, "isError", False):
        raise ToolExecutionError(
            f"MCP tool returned an error: {tool_name}",
            details={"tool_name": tool_name, "content": extract_error_text(result)},
        )

    structured_content = getattr(result, "structuredContent", None)
    if isinstance(structured_content, dict):
        return structured_content
    if structured_content is not None:
        return {"result": structured_content}

    text_fragments = []
    for content in getattr(result, "content", []):
        text = getattr(content, "text", None)
        if not text:
            continue
        text_fragments.append(text)
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
        return {"result": parsed}

    if text_fragments:
        return {"text": "\n".join(text_fragments)}
    return {}


def extract_error_text(result: Any) -> str:
    texts = []
    for content in getattr(result, "content", []):
        text = getattr(content, "text", None)
        if text:
            texts.append(text)
    return "\n".join(texts)
