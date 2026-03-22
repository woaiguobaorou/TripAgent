from __future__ import annotations

from pathlib import Path

from app.core.llm import StructuredLLMClient
from app.core.observability import ObservabilityService
from app.graph.state import TripPlanningState
from app.models.internal import POISearchPlan
from app.tools.amap_adapter import AmapToolAdapter


PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "executor" / "poi_system.md"
SHARED_PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "shared" / "travel_domain.md"


class POIExecutorNode:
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
        async with self._observability.node_span(
            trace_id=state["trace_id"],
            node_name="poi_executor",
            payload={"city": request.city, "travel_days": request.travel_days},
        ):
            search_plan = await self._llm.ainvoke_structured(
                system_prompt=self._system_prompt,
                user_payload=payload,
                output_model=POISearchPlan,
                callbacks=self._observability.get_callbacks(),
                metadata={"trace_id": state["trace_id"], "node_name": "poi_executor"},
            )
            candidates = await self._amap_adapter.search_pois(
                city=request.city,
                keywords=search_plan.keywords,
                limit=max(request.travel_days * 3, 6),
                trace_id=state["trace_id"],
            )
        self._observability.log_node_output(
            trace_id=state["trace_id"],
            node_name="poi_executor",
            output={
                "search_keywords": search_plan.keywords,
                "candidate_count": len(candidates),
            },
        )
        return {"poi_candidates": candidates}

    def _load_prompt(self) -> str:
        executor_prompt = PROMPT_PATH.read_text(encoding="utf-8").strip()
        shared_prompt = SHARED_PROMPT_PATH.read_text(encoding="utf-8").strip()
        return f"{shared_prompt}\n\n{executor_prompt}"
