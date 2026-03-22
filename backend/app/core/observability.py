from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from typing import Any

from app.core.config import Settings


class ObservabilityService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._langfuse_handler: Any | None = None
        self._langfuse_client: Any | None = None
        self._langfuse_callback_unavailable = False
        self._langfuse_traces: dict[str, Any] = {}
        self._recent_node_spans: dict[tuple[str, str], Any] = {}
        self.logger = logging.getLogger("tripagent")
        self._configure_logging()

    def _configure_logging(self) -> None:
        if not logging.getLogger().handlers:
            logging.basicConfig(
                level=getattr(logging, self._settings.log_level.upper(), logging.INFO),
                format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
            )

    def get_callbacks(self) -> list[Any]:
        if not self.is_langfuse_enabled():
            return []
        if self._langfuse_handler is None:
            try:
                from langfuse.callback import CallbackHandler
            except ModuleNotFoundError as exc:
                if not self._langfuse_callback_unavailable:
                    self.logger.warning(
                        "langfuse.callback.unavailable error=%s; fallback to direct SDK tracing only",
                        str(exc),
                    )
                    self._langfuse_callback_unavailable = True
                return []
            self._langfuse_handler = CallbackHandler(
                public_key=self._settings.langfuse_public_key,
                secret_key=self._settings.langfuse_secret_key,
                host=self._settings.langfuse_host,
            )
        return [self._langfuse_handler]

    def log_node_output(self, *, trace_id: str, node_name: str, output: Any) -> None:
        output_summary = summarize_for_logging(output)
        self.logger.info(
            "node.output trace_id=%s node=%s output=%s",
            trace_id,
            node_name,
            output_summary,
        )
        if span := self._recent_node_spans.pop((trace_id, node_name), None):
            try:
                span.update(output=output_summary)
            except Exception:  # pragma: no cover - external SDK failures are non-critical
                self.logger.debug("langfuse.node.output.update.failed trace_id=%s node=%s", trace_id, node_name)
        trace = self._get_langfuse_trace(trace_id)
        if trace is not None:
            try:
                trace.event(
                    name=f"{node_name}.output",
                    output=output_summary,
                    metadata={"trace_id": trace_id, "node_name": node_name, "kind": "node_output"},
                )
            except Exception:  # pragma: no cover - external SDK failures are non-critical
                self.logger.debug("langfuse.node.output.event.failed trace_id=%s node=%s", trace_id, node_name)

    @asynccontextmanager
    async def node_span(self, *, trace_id: str, node_name: str, payload: dict[str, Any] | None = None):
        start = time.perf_counter()
        payload_summary = summarize_for_logging(payload or {})
        self.logger.info(
            "node.start trace_id=%s node=%s payload=%s",
            trace_id,
            node_name,
            payload_summary,
        )
        span = self.start_node_observation(
            trace_id=trace_id,
            node_name=node_name,
            payload=payload_summary,
        )
        try:
            yield
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            self.logger.exception(
                "node.error trace_id=%s node=%s duration_ms=%s",
                trace_id,
                node_name,
                duration_ms,
            )
            self.finish_node_observation(
                trace_id=trace_id,
                node_name=node_name,
                span=span,
                duration_ms=duration_ms,
                error=exc,
            )
            raise
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        self.logger.info(
            "node.success trace_id=%s node=%s duration_ms=%s",
            trace_id,
            node_name,
            duration_ms,
        )
        self.finish_node_observation(
            trace_id=trace_id,
            node_name=node_name,
            span=span,
            duration_ms=duration_ms,
        )

    def is_langfuse_enabled(self) -> bool:
        return bool(self._settings.langfuse_public_key and self._settings.langfuse_secret_key)

    def start_node_observation(self, *, trace_id: str, node_name: str, payload: Any) -> Any | None:
        trace = self._get_langfuse_trace(trace_id)
        if trace is None:
            return None
        try:
            return trace.span(
                name=node_name,
                input=payload,
                metadata={"trace_id": trace_id, "node_name": node_name, "kind": "graph_node"},
            )
        except Exception:  # pragma: no cover - external SDK failures are non-critical
            self.logger.debug("langfuse.node.span.start.failed trace_id=%s node=%s", trace_id, node_name)
            return None

    def finish_node_observation(
        self,
        *,
        trace_id: str,
        node_name: str,
        span: Any | None,
        duration_ms: float,
        error: Exception | None = None,
    ) -> None:
        if span is None:
            return
        key = (trace_id, node_name)
        try:
            metadata = {"trace_id": trace_id, "node_name": node_name, "duration_ms": duration_ms}
            if error is not None:
                span.end(
                    level="ERROR",
                    status_message=str(error),
                    output={"error": str(error)},
                    metadata=metadata,
                )
                self._recent_node_spans.pop(key, None)
                return
            span.end(metadata=metadata)
            self._recent_node_spans[key] = span
        except Exception:  # pragma: no cover - external SDK failures are non-critical
            self.logger.debug("langfuse.node.span.finish.failed trace_id=%s node=%s", trace_id, node_name)
            self._recent_node_spans.pop(key, None)

    def start_mcp_observation(self, *, trace_id: str | None, tool_name: str, arguments: Any) -> Any | None:
        if not trace_id:
            return None
        trace = self._get_langfuse_trace(trace_id)
        if trace is None:
            return None
        try:
            return trace.span(
                name=f"mcp:{tool_name}",
                input=summarize_for_logging(arguments),
                metadata={"trace_id": trace_id, "tool_name": tool_name, "kind": "mcp_call"},
            )
        except Exception:  # pragma: no cover - external SDK failures are non-critical
            self.logger.debug("langfuse.mcp.span.start.failed trace_id=%s tool=%s", trace_id, tool_name)
            return None

    def finish_mcp_observation(
        self,
        *,
        trace_id: str | None,
        tool_name: str,
        span: Any | None,
        duration_ms: float,
        arguments: Any,
        response: Any | None = None,
        error: Exception | None = None,
    ) -> None:
        if not trace_id or span is None:
            return
        try:
            metadata = {
                "trace_id": trace_id,
                "tool_name": tool_name,
                "duration_ms": duration_ms,
                "arguments": summarize_for_logging(arguments),
            }
            if error is not None:
                span.end(
                    level="ERROR",
                    status_message=str(error),
                    output={"error": str(error)},
                    metadata=metadata,
                )
                return
            span.end(
                output=summarize_for_logging(response),
                metadata=metadata,
            )
        except Exception:  # pragma: no cover - external SDK failures are non-critical
            self.logger.debug("langfuse.mcp.span.finish.failed trace_id=%s tool=%s", trace_id, tool_name)

    def start_llm_observation(
        self,
        *,
        trace_id: str | None,
        node_name: str | None,
        model_name: str,
        system_prompt: str,
        user_payload: Any,
        output_model: str,
    ) -> Any | None:
        if not trace_id:
            return None
        trace = self._get_langfuse_trace(trace_id)
        if trace is None:
            return None
        try:
            return trace.generation(
                name=f"llm:{node_name or model_name}",
                model=model_name,
                input={
                    "system_prompt": system_prompt,
                    "user_payload": summarize_for_logging(user_payload),
                    "output_model": output_model,
                },
                metadata={"trace_id": trace_id, "node_name": node_name, "model_name": model_name, "kind": "llm_call"},
            )
        except Exception:  # pragma: no cover - external SDK failures are non-critical
            self.logger.debug("langfuse.llm.generation.start.failed trace_id=%s node=%s", trace_id, node_name)
            return None

    def finish_llm_observation(
        self,
        *,
        trace_id: str | None,
        node_name: str | None,
        generation: Any | None,
        model_name: str,
        output: Any | None = None,
        usage_details: dict[str, int] | None = None,
        metadata: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        if not trace_id or generation is None:
            return
        try:
            merged_metadata = {"trace_id": trace_id, "node_name": node_name, "model_name": model_name}
            if metadata:
                merged_metadata.update(metadata)
            if error is not None:
                generation.end(
                    level="ERROR",
                    status_message=str(error),
                    output={"error": str(error)},
                    metadata=merged_metadata,
                    model=model_name,
                )
                return
            generation.end(
                output=summarize_for_logging(output),
                usage_details=usage_details,
                metadata=merged_metadata,
                model=model_name,
            )
        except Exception:  # pragma: no cover - external SDK failures are non-critical
            self.logger.debug("langfuse.llm.generation.finish.failed trace_id=%s node=%s", trace_id, node_name)

    def _get_langfuse_trace(self, trace_id: str | None) -> Any | None:
        if not trace_id:
            return None
        client = self._get_langfuse_client()
        if client is None:
            return None
        if trace_id not in self._langfuse_traces:
            self._langfuse_traces[trace_id] = client.trace(
                id=trace_id,
                name="trip_planning_request",
                metadata={
                    "app_name": self._settings.app_name,
                    "environment": self._settings.app_env,
                },
            )
        return self._langfuse_traces[trace_id]

    def _get_langfuse_client(self) -> Any | None:
        if not self.is_langfuse_enabled():
            return None
        if self._langfuse_client is None:
            from langfuse import Langfuse

            self._langfuse_client = Langfuse(
                public_key=self._settings.langfuse_public_key,
                secret_key=self._settings.langfuse_secret_key,
                host=self._settings.langfuse_host,
                environment=self._settings.app_env,
            )
        return self._langfuse_client


def summarize_for_logging(value: Any, *, depth: int = 0) -> Any:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")

    if depth >= 2:
        if isinstance(value, list):
            return {"count": len(value)}
        if isinstance(value, dict):
            return {"keys": sorted(value.keys())[:8]}
        return truncate_scalar(value)

    if isinstance(value, dict):
        summary: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 12:
                summary["__truncated_keys__"] = len(value) - 12
                break
            if isinstance(item, list):
                summary[key] = {
                    "count": len(item),
                    "sample": [summarize_for_logging(entry, depth=depth + 1) for entry in item[:2]],
                }
                continue
            if isinstance(item, dict):
                summary[key] = summarize_for_logging(item, depth=depth + 1)
                continue
            summary[key] = truncate_scalar(item)
        return summary

    if isinstance(value, list):
        return {
            "count": len(value),
            "sample": [summarize_for_logging(item, depth=depth + 1) for item in value[:2]],
        }

    return truncate_scalar(value)


def truncate_scalar(value: Any) -> Any:
    if isinstance(value, str) and len(value) > 120:
        return f"{value[:117]}..."
    return value
