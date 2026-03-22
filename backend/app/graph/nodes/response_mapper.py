from __future__ import annotations

from app.graph.state import TripPlanningState
from app.models.responses import TripPlanResponse


class ResponseMapperNode:
    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        return {
            "response": TripPlanResponse(
                success=True,
                message="旅行计划生成成功",
                data=state["trip_plan"],
            )
        }
