from __future__ import annotations

from collections.abc import Mapping, Sequence
import json
import logging
import re
from typing import Any, Protocol, TypeVar

from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI
from pydantic import BaseModel

from app.core.config import Settings
from app.core.exceptions import ConfigurationError, LLMExecutionError
from app.core.observability import ObservabilityService


TModel = TypeVar("TModel", bound=BaseModel)


class StructuredLLMClient(Protocol):
    async def ainvoke_structured(
        self,
        *,
        system_prompt: str,
        user_payload: Mapping[str, Any],
        output_model: type[TModel],
        callbacks: Sequence[Any] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> TModel:
        ...


class LangChainStructuredLLMClient:
    def __init__(
        self,
        *,
        model_name: str,
        settings: Settings,
        observability: ObservabilityService | None = None,
    ) -> None:
        if not settings.openai_api_key:
            raise ConfigurationError("OPENAI_API_KEY is not configured.")
        self._settings = settings
        self._model_name = model_name
        self._observability = observability
        self._logger = logging.getLogger("tripagent")
        self._model = ChatOpenAI(
            model=model_name,
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            temperature=0,
            timeout=settings.openai_request_timeout_seconds,
        )

    async def ainvoke_structured(
        self,
        *,
        system_prompt: str,
        user_payload: Mapping[str, Any],
        output_model: type[TModel],
        callbacks: Sequence[Any] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> TModel:
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", system_prompt),
                (
                    "human",
                    "请严格返回合法 JSON，且只返回 JSON 对象本身，不要输出 <think>、Markdown 代码块、解释文字。\n{payload}",
                ),
            ]
        )
        payload = json.dumps(user_payload, ensure_ascii=False, default=str)
        prefer_native_structured = self._prefer_native_structured_output()
        trace_id = str(metadata.get("trace_id")) if metadata and metadata.get("trace_id") else None
        node_name = str(metadata.get("node_name")) if metadata and metadata.get("node_name") else None
        generation = None
        if self._observability is not None:
            generation = self._observability.start_llm_observation(
                trace_id=trace_id,
                node_name=node_name,
                model_name=self._model_name,
                system_prompt=system_prompt,
                user_payload=user_payload,
                output_model=output_model.__name__,
            )

        if prefer_native_structured:
            chain = prompt | self._model.with_structured_output(output_model)
            try:
                result = await chain.ainvoke(
                    {"payload": payload},
                    config={"callbacks": list(callbacks or []), "metadata": dict(metadata or {})},
                )
                parsed_result = result if isinstance(result, output_model) else output_model.model_validate(result)
                if self._observability is not None:
                    self._observability.finish_llm_observation(
                        trace_id=trace_id,
                        node_name=node_name,
                        generation=generation,
                        model_name=self._model_name,
                        output=parsed_result,
                        metadata={"provider_mode": "native_structured"},
                    )
                return parsed_result
            except Exception as exc:
                self._logger.warning(
                    "llm.structured_output.fallback model=%s base_url=%s error=%s",
                    self._model_name,
                    self._settings.openai_base_url or "default",
                    str(exc),
                )

        fallback_chain = prompt | self._model
        try:
            message = await fallback_chain.ainvoke(
                {"payload": payload},
                config={"callbacks": list(callbacks or []), "metadata": dict(metadata or {})},
            )
            content = message.content if hasattr(message, "content") else message
            json_text = extract_json_text(content)
            parsed_result = output_model.model_validate_json(json_text)
            if self._observability is not None:
                self._observability.finish_llm_observation(
                    trace_id=trace_id,
                    node_name=node_name,
                    generation=generation,
                    model_name=self._model_name,
                    output=parsed_result,
                    usage_details=extract_usage_details(message),
                    metadata={"provider_mode": "fallback_json"},
                )
            return parsed_result
        except Exception as exc:  # pragma: no cover - provider specific failures
            if self._observability is not None:
                self._observability.finish_llm_observation(
                    trace_id=trace_id,
                    node_name=node_name,
                    generation=generation,
                    model_name=self._model_name,
                    metadata={"provider_mode": "fallback_json"},
                    error=exc,
                )
            raise LLMExecutionError("LLM invocation failed.", details={"error": str(exc)}) from exc

    def _prefer_native_structured_output(self) -> bool:
        base_url = self._settings.openai_base_url or ""
        return not base_url or "api.openai.com" in base_url


class LLMClientFactory:
    def __init__(self, settings: Settings, observability: ObservabilityService | None = None) -> None:
        self._settings = settings
        self._observability = observability
        self._clients: dict[str, StructuredLLMClient] = {}
        self._logger = logging.getLogger("tripagent")

    def create(self, role: str) -> StructuredLLMClient:
        if role not in self._clients:
            model_name = {
                "planner": self._settings.planner_model,
                "executor": self._settings.executor_model,
                "composer": self._settings.composer_model,
                "repair": self._settings.repair_model,
            }.get(role)
            if model_name is None:
                raise ConfigurationError(f"Unsupported LLM role: {role}")
            self._logger.info(
                "llm.init.start role=%s model=%s base_url=%s timeout=%ss",
                role,
                model_name,
                self._settings.openai_base_url or "default",
                self._settings.openai_request_timeout_seconds,
            )
            self._clients[role] = LangChainStructuredLLMClient(
                model_name=model_name,
                settings=self._settings,
                observability=self._observability,
            )
            self._logger.info("llm.init.success role=%s model=%s", role, model_name)
        return self._clients[role]

    async def probe(self, role: str = "planner") -> dict[str, Any]:
        model_name = {
            "planner": self._settings.planner_model,
            "executor": self._settings.executor_model,
            "composer": self._settings.composer_model,
            "repair": self._settings.repair_model,
        }.get(role)
        if model_name is None:
            raise ConfigurationError(f"Unsupported LLM role: {role}")
        if not self._settings.openai_api_key:
            raise ConfigurationError("OPENAI_API_KEY is not configured.")

        client = AsyncOpenAI(
            api_key=self._settings.openai_api_key,
            base_url=self._settings.openai_base_url,
            timeout=self._settings.openai_request_timeout_seconds,
        )
        try:
            model = await client.models.retrieve(model_name)
            return {
                "status": "ok",
                "role": role,
                "model": getattr(model, "id", model_name),
                "probe_method": "models.retrieve",
            }
        except Exception as model_exc:
            try:
                await client.chat.completions.create(
                    model=model_name,
                    messages=[{"role": "user", "content": "ping"}],
                    max_tokens=1,
                    temperature=0,
                )
                return {
                    "status": "ok",
                    "role": role,
                    "model": model_name,
                    "probe_method": "chat.completions",
                }
            except Exception as chat_exc:
                raise LLMExecutionError(
                    "OpenAI connectivity probe failed.",
                    details={
                        "role": role,
                        "model": model_name,
                        "model_probe_error": str(model_exc),
                        "chat_probe_error": str(chat_exc),
                    },
                ) from chat_exc


def extract_json_text(content: Any) -> str:
    if isinstance(content, list):
        content = "".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)
    text = str(content).strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    fence_candidates = re.findall(r"```(?:[a-zA-Z0-9_-]+)?\s*(.*?)```", text, flags=re.DOTALL)
    for fenced_text in fence_candidates:
        candidate = try_extract_json_candidate(fenced_text)
        if candidate is not None:
            return candidate

    candidate = try_extract_json_candidate(text)
    if candidate is not None:
        return candidate

    raise ValueError(f"Model response does not contain valid JSON: {text[:500]}")


def is_valid_json(text: str) -> bool:
    try:
        json.loads(text)
        return True
    except json.JSONDecodeError:
        return False


def try_extract_json_candidate(text: str) -> str | None:
    decoder = json.JSONDecoder()
    stripped = text.strip()
    if not stripped:
        return None

    direct_candidate = raw_decode_json_prefix(decoder, stripped)
    if direct_candidate is not None:
        return direct_candidate

    # 某些兼容 OpenAI 的提供方会在 JSON 前后混入少量说明文字，这里只截取第一段完整 JSON。
    for index, char in enumerate(stripped):
        if char not in "[{":
            continue
        candidate = raw_decode_json_prefix(decoder, stripped[index:])
        if candidate is not None:
            return candidate
    return None


def raw_decode_json_prefix(decoder: json.JSONDecoder, text: str) -> str | None:
    try:
        _, end = decoder.raw_decode(text.lstrip())
    except json.JSONDecodeError:
        return None
    stripped = text.lstrip()
    return stripped[:end]


def extract_usage_details(message: Any) -> dict[str, int] | None:
    usage_metadata = getattr(message, "usage_metadata", None)
    if isinstance(usage_metadata, Mapping):
        normalized = {
            str(key): int(value)
            for key, value in usage_metadata.items()
            if isinstance(value, (int, float))
        }
        if normalized:
            return normalized

    response_metadata = getattr(message, "response_metadata", None)
    if isinstance(response_metadata, Mapping):
        token_usage = response_metadata.get("token_usage")
        if isinstance(token_usage, Mapping):
            normalized = {
                str(key): int(value)
                for key, value in token_usage.items()
                if isinstance(value, (int, float))
            }
            if normalized:
                return normalized
    return None
