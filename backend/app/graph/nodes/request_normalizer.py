from __future__ import annotations

from app.graph.state import TripPlanningState


class RequestNormalizerNode:
    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        request = state["request"]
        # 这里只做确定性的输入清洗，不在该节点引入任何推理逻辑。
        normalized_preferences = list(dict.fromkeys(request.preferences))
        normalized_request = request.model_copy(
            update={
                "city": request.city.strip(),
                "preferences": normalized_preferences,
                "free_text_input": request.free_text_input.strip(),
            }
        )
        return {"request": normalized_request}
