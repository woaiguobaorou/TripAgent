from __future__ import annotations

from app.core.exceptions import ErrorCode
from app.core.observability import ObservabilityService
from app.graph.state import TripPlanningState
from app.models.internal import ExecutionError
from app.memory.profile_memory import ProfileMemoryService


class MemoryWriterNode:
    def __init__(self, memory_service: ProfileMemoryService, observability: ObservabilityService) -> None:
        self._memory_service = memory_service
        self._observability = observability

    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        try:
            async with self._observability.node_span(
                trace_id=state["trace_id"],
                node_name="memory_writer",
                payload={"user_id": state["user_id"]},
            ):
                await self._memory_service.write_from_request(
                    user_id=state["user_id"],
                    request=state["request"],
                )
        except Exception as exc:  # pragma: no cover - persistence failures are environment dependent
            return {
                "errors": [
                    ExecutionError(
                        code=ErrorCode.INTERNAL_ERROR,
                        message=str(exc),
                        node="memory_writer",
                        blocking=False,
                    )
                ]
            }
        self._observability.log_node_output(
            trace_id=state["trace_id"],
            node_name="memory_writer",
            output={"written": True},
        )
        return {}
