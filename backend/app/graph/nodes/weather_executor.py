from __future__ import annotations

from app.core.exceptions import ErrorCode
from app.core.observability import ObservabilityService
from app.graph.state import TripPlanningState
from app.models.internal import ExecutionError
from app.tools.amap_adapter import AmapToolAdapter


class WeatherExecutorNode:
    def __init__(self, amap_adapter: AmapToolAdapter, observability: ObservabilityService) -> None:
        self._amap_adapter = amap_adapter
        self._observability = observability

    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        request = state["request"]
        try:
            async with self._observability.node_span(
                trace_id=state["trace_id"],
                node_name="weather_executor",
                payload={"city": request.city},
            ):
                forecasts = await self._amap_adapter.weather_forecast(
                    city=request.city,
                    start_date=request.start_date,
                    end_date=request.end_date,
                    trace_id=state["trace_id"],
                )
        except Exception as exc:  # pragma: no cover - depends on external tool failures
            # 天气按 Phase 1 规划允许降级，不阻塞主链路。
            return {
                "weather_data": [],
                "errors": [
                    ExecutionError(
                        code=ErrorCode.MCP_ERROR,
                        message=str(exc),
                        node="weather_executor",
                        blocking=False,
                    )
                ],
            }
        self._observability.log_node_output(
            trace_id=state["trace_id"],
            node_name="weather_executor",
            output={"forecast_count": len(forecasts)},
        )
        return {"weather_data": forecasts}
