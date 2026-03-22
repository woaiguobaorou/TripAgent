from __future__ import annotations

from pathlib import Path

from app.core.llm import StructuredLLMClient
from app.core.observability import ObservabilityService
from app.graph.state import TripPlanningState
from app.models.internal import PlanningBrief


PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "planner" / "system.md"
SHARED_PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "shared" / "travel_domain.md"


class PlannerNode:
    def __init__(self, llm: StructuredLLMClient, observability: ObservabilityService) -> None:
        self._llm = llm
        self._observability = observability
        self._system_prompt = self._load_prompt()

    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        request = state["request"]
        # planner 只负责把用户需求和记忆整理成结构化 brief，不直接拼最终 TripPlan。
        payload = {
            "request": request.model_dump(mode="json"),
            "memory_summary": state.get("memory_summary", {}),
        }
        async with self._observability.node_span(
            trace_id=state["trace_id"],
            node_name="planner",
            payload={"city": request.city, "travel_days": request.travel_days},
        ):
            planning_brief = await self._llm.ainvoke_structured(
                system_prompt=self._system_prompt,
                user_payload=payload,
                output_model=PlanningBrief,
                callbacks=self._observability.get_callbacks(),
                metadata={"trace_id": state["trace_id"], "node_name": "planner"},
            )
        self._observability.log_node_output(
            trace_id=state["trace_id"],
            node_name="planner",
            output={
                "city": planning_brief.city,
                "daily_plan_count": len(planning_brief.daily_plan),
                "poi_search_keyword_count": len(planning_brief.poi_search_keywords),
                "hotel_search_keyword_count": len(planning_brief.hotel_search_keywords),
            },
        )
        return {"planning_brief": planning_brief}

    def _load_prompt(self) -> str:
        planner_prompt = PROMPT_PATH.read_text(encoding="utf-8").strip()
        shared_prompt = SHARED_PROMPT_PATH.read_text(encoding="utf-8").strip()
        return f"{shared_prompt}\n\n{planner_prompt}"
