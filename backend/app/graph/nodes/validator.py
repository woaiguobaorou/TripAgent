from __future__ import annotations

from collections.abc import Sequence

from app.core.observability import ObservabilityService
from app.graph.state import TripPlanningState
from app.models.internal import POICandidate, ValidationIssue, ValidationReport
from app.models.requests import TripRequest
from app.models.responses import TripPlan


def validate_trip_plan(
    *,
    trip_plan: TripPlan,
    request: TripRequest,
    poi_candidates: Sequence[POICandidate],
) -> ValidationReport:
    issues: list[ValidationIssue] = []
    # 这里实现 PLAN.md 中定义的硬规则，确保前端渲染和真实坐标来源都可信。
    if trip_plan.city != request.city:
        issues.append(ValidationIssue(path="city", message="city must equal the request value"))
    if trip_plan.start_date != request.start_date:
        issues.append(ValidationIssue(path="start_date", message="start_date must equal the request value"))
    if trip_plan.end_date != request.end_date:
        issues.append(ValidationIssue(path="end_date", message="end_date must equal the request value"))
    if not trip_plan.overall_suggestions:
        issues.append(ValidationIssue(path="overall_suggestions", message="overall_suggestions is required"))
    if len(trip_plan.days) != request.travel_days:
        issues.append(ValidationIssue(path="days", message="days length must equal travel_days"))
    candidate_locations = {
        (candidate.name, candidate.location.longitude, candidate.location.latitude)
        for candidate in poi_candidates
    }
    for day_index, day in enumerate(trip_plan.days):
        if day.day_index != day_index:
            issues.append(
                ValidationIssue(
                    path=f"days[{day_index}].day_index",
                    message="day_index must start from 0 and increase continuously",
                )
            )
        if not day.description:
            issues.append(ValidationIssue(path=f"days[{day_index}].description", message="description is required"))
        if not day.transportation:
            issues.append(ValidationIssue(path=f"days[{day_index}].transportation", message="transportation is required"))
        if not day.accommodation:
            issues.append(ValidationIssue(path=f"days[{day_index}].accommodation", message="accommodation is required"))
        if not day.attractions:
            issues.append(ValidationIssue(path=f"days[{day_index}].attractions", message="at least one attraction is required"))
        if not day.meals:
            issues.append(ValidationIssue(path=f"days[{day_index}].meals", message="at least one meal is required"))
        for attraction_index, attraction in enumerate(day.attractions):
            if not attraction.name:
                issues.append(ValidationIssue(path=f"days[{day_index}].attractions[{attraction_index}].name", message="name is required"))
            if not attraction.address:
                issues.append(
                    ValidationIssue(
                        path=f"days[{day_index}].attractions[{attraction_index}].address",
                        message="address is required",
                    )
                )
            if not attraction.description:
                issues.append(
                    ValidationIssue(
                        path=f"days[{day_index}].attractions[{attraction_index}].description",
                        message="description is required",
                    )
                )
            if attraction.visit_duration <= 0:
                issues.append(
                    ValidationIssue(
                        path=f"days[{day_index}].attractions[{attraction_index}].visit_duration",
                        message="visit_duration must be positive",
                    )
                )
            if attraction.location is None:
                issues.append(
                    ValidationIssue(
                        path=f"days[{day_index}].attractions[{attraction_index}].location",
                        message="location is required",
                    )
                )
                continue
            if (
                attraction.name,
                attraction.location.longitude,
                attraction.location.latitude,
            ) not in candidate_locations:
                issues.append(
                    ValidationIssue(
                        path=f"days[{day_index}].attractions[{attraction_index}].location",
                        message="location must come from poi_candidates",
                    )
                )
        for meal_index, meal in enumerate(day.meals):
            if not meal.type:
                issues.append(ValidationIssue(path=f"days[{day_index}].meals[{meal_index}].type", message="type is required"))
            if not meal.name:
                issues.append(ValidationIssue(path=f"days[{day_index}].meals[{meal_index}].name", message="name is required"))
    if trip_plan.budget is not None:
        computed_total = (
            trip_plan.budget.total_attractions
            + trip_plan.budget.total_hotels
            + trip_plan.budget.total_meals
            + trip_plan.budget.total_transportation
        )
        if trip_plan.budget.total != computed_total:
            issues.append(ValidationIssue(path="budget.total", message="budget total must equal the sum of all budget items"))
    return ValidationReport(success=not issues, issues=issues)


class ValidatorNode:
    def __init__(self, observability: ObservabilityService) -> None:
        self._observability = observability

    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        async with self._observability.node_span(
            trace_id=state["trace_id"],
            node_name="validator",
            payload={"retry_count": state.get("retry_count", 0)},
        ):
            report = validate_trip_plan(
                trip_plan=state["trip_plan"],
                request=state["request"],
                poi_candidates=state.get("poi_candidates", []),
            )
        self._observability.log_node_output(
            trace_id=state["trace_id"],
            node_name="validator",
            output={"success": report.success, "issue_count": len(report.issues)},
        )
        return {"validation_report": report}
