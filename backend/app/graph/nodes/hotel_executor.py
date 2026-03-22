from __future__ import annotations

from pathlib import Path

from app.core.exceptions import ErrorCode
from app.core.llm import StructuredLLMClient
from app.core.observability import ObservabilityService
from app.graph.state import TripPlanningState
from app.models.internal import ExecutionError, HotelSearchPlan
from app.tools.amap_adapter import AmapToolAdapter


PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "executor" / "hotel_system.md"
SHARED_PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "shared" / "travel_domain.md"


class HotelExecutorNode:
    def __init__(
        self,
        llm: StructuredLLMClient,
        amap_adapter: AmapToolAdapter,
        observability: ObservabilityService,
    ) -> None:
        self._llm = llm
        self._amap_adapter = amap_adapter
        self._observability = observability
        self._system_prompt = self._load_prompt()

    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        request = state["request"]
        brief = state["planning_brief"]
        payload = {
            "request": request.model_dump(mode="json"),
            "planning_brief": brief.model_dump(mode="json"),
        }
        try:
            async with self._observability.node_span(
                trace_id=state["trace_id"],
                node_name="hotel_executor",
                payload={"city": request.city, "accommodation": request.accommodation},
            ):
                search_plan = await self._llm.ainvoke_structured(
                    system_prompt=self._system_prompt,
                    user_payload=payload,
                    output_model=HotelSearchPlan,
                    callbacks=self._observability.get_callbacks(),
                    metadata={"trace_id": state["trace_id"], "node_name": "hotel_executor"},
                )
                hotels = await self._amap_adapter.search_hotels(
                    city=request.city,
                    keywords=search_plan.keywords,
                    accommodation=request.accommodation,
                    limit=max(request.travel_days, 1),
                    trace_id=state["trace_id"],
                )
        except Exception as exc:  # pragma: no cover - depends on external tool failures
            return {
                "hotel_candidates": [],
                "errors": [
                    ExecutionError(
                        code=ErrorCode.MCP_ERROR,
                        message=str(exc),
                        node="hotel_executor",
                        blocking=False,
                    )
                ],
            }
        self._observability.log_node_output(
            trace_id=state["trace_id"],
            node_name="hotel_executor",
            output={
                "search_keywords": search_plan.keywords,
                "hotel_count": len(hotels),
            },
        )
        return {"hotel_candidates": hotels}

    def _load_prompt(self) -> str:
        executor_prompt = PROMPT_PATH.read_text(encoding="utf-8").strip()
        shared_prompt = SHARED_PROMPT_PATH.read_text(encoding="utf-8").strip()
        return f"{shared_prompt}\n\n{executor_prompt}"
