from __future__ import annotations

from operator import add
from typing import Annotated, Any

from typing_extensions import TypedDict

from app.models.internal import ExecutionError, HotelCandidate, PlanningBrief, POICandidate, ValidationReport
from app.models.requests import TripRequest
from app.models.responses import TripPlan, TripPlanResponse, WeatherInfo


class TripPlanningState(TypedDict, total=False):
    request: TripRequest
    user_id: str
    trace_id: str
    memory_summary: dict[str, Any]
    planning_brief: PlanningBrief
    poi_candidates: Annotated[list[POICandidate], add]
    hotel_candidates: Annotated[list[HotelCandidate], add]
    weather_data: list[WeatherInfo]
    trip_plan: TripPlan | None
    validation_report: ValidationReport | None
    retry_count: int
    errors: Annotated[list[ExecutionError], add]
    response: TripPlanResponse | None
