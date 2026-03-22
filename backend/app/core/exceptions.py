from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    CONFIGURATION_ERROR = "configuration_error"
    INTERNAL_ERROR = "internal_error"
    LLM_ERROR = "llm_error"
    MCP_ERROR = "mcp_error"
    VALIDATION_ERROR = "validation_error"


class TripAgentError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode = ErrorCode.INTERNAL_ERROR,
        status_code: int = 500,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


class ConfigurationError(TripAgentError):
    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            code=ErrorCode.CONFIGURATION_ERROR,
            status_code=500,
            details=details,
        )


class LLMExecutionError(TripAgentError):
    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            code=ErrorCode.LLM_ERROR,
            status_code=502,
            details=details,
        )


class ToolExecutionError(TripAgentError):
    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            code=ErrorCode.MCP_ERROR,
            status_code=502,
            details=details,
        )


class ValidationFailedError(TripAgentError):
    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            code=ErrorCode.VALIDATION_ERROR,
            status_code=422,
            details=details,
        )
