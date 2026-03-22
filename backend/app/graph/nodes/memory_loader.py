from __future__ import annotations

from app.core.observability import ObservabilityService
from app.graph.state import TripPlanningState
from app.memory.profile_memory import ProfileMemoryService


class MemoryLoaderNode:
    def __init__(self, memory_service: ProfileMemoryService, observability: ObservabilityService) -> None:
        self._memory_service = memory_service
        self._observability = observability

    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        async with self._observability.node_span(
            trace_id=state["trace_id"],
            node_name="memory_loader",
            payload={"user_id": state["user_id"]},
        ):
            # Phase 1 只读取 JSON 版 profile 摘要，不阻塞 planner 的输入结构。
            memory_summary = await self._memory_service.load_summary(state["user_id"])
        self._observability.log_node_output(
            trace_id=state["trace_id"],
            node_name="memory_loader",
            output={"memory_keys": sorted(memory_summary.keys())},
        )
        return {"memory_summary": memory_summary}
