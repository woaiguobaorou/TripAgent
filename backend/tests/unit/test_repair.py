from datetime import date

from app.graph.nodes.repair import apply_trip_plan_patch, build_deterministic_patch
from app.models.internal import POICandidate, TripPlanPatch, TripPlanPatchOperation, ValidationIssue
from app.models.requests import TripRequest
from app.models.responses import Attraction, Budget, DayPlan, Location, Meal, TripPlan


def build_request() -> TripRequest:
    return TripRequest(
        city="北京",
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 1),
        travel_days=1,
        transportation="公共交通",
        accommodation="舒适型酒店",
        preferences=["历史文化"],
        free_text_input="",
    )


def build_trip_plan() -> TripPlan:
    return TripPlan(
        city="北平",
        start_date=date(2026, 4, 2),
        end_date=date(2026, 4, 2),
        overall_suggestions="错峰出行",
        budget=Budget(
            total_attractions=60,
            total_hotels=400,
            total_meals=80,
            total_transportation=30,
            total=0,
        ),
        days=[
            DayPlan(
                date=date(2026, 4, 1),
                day_index=5,
                description="历史文化一日游",
                transportation="地铁+步行",
                accommodation="舒适型酒店",
                attractions=[
                    Attraction(
                        name="故宫",
                        address=None,
                        location=None,
                        visit_duration=180,
                        description=None,
                    )
                ],
                meals=[Meal(type="lunch", name="炸酱面")],
            )
        ],
    )


def test_build_deterministic_patch_repairs_fact_and_structure_issues() -> None:
    trip_plan = build_trip_plan()
    candidate = POICandidate(
        name="故宫博物院",
        address="北京市东城区景山前街4号",
        location=Location(longitude=116.397, latitude=39.916),
        description="北京核心历史文化地标",
        category="历史文化",
        rating=4.9,
        ticket_price=60,
        visit_duration=180,
    )
    patch = build_deterministic_patch(
        trip_plan=trip_plan,
        request=build_request(),
        validation_issues=[
            ValidationIssue(path="city", message="city must equal the request value"),
            ValidationIssue(path="start_date", message="start_date must equal the request value"),
            ValidationIssue(path="end_date", message="end_date must equal the request value"),
            ValidationIssue(path="budget.total", message="budget total must equal the sum of all budget items"),
            ValidationIssue(path="days[0].day_index", message="day_index must start from 0 and increase continuously"),
            ValidationIssue(path="days[0].attractions[0].location", message="location must come from poi_candidates"),
        ],
        poi_candidates=[candidate],
    )

    patched_paths = {operation.path for operation in patch.operations}

    assert "city" in patched_paths
    assert "start_date" in patched_paths
    assert "end_date" in patched_paths
    assert "budget.total" in patched_paths
    assert "days[0].day_index" in patched_paths
    assert "days[0].attractions[0].name" in patched_paths
    assert "days[0].attractions[0].address" in patched_paths
    assert "days[0].attractions[0].location" in patched_paths
    assert "days[0].attractions[0].description" in patched_paths


def test_apply_trip_plan_patch_updates_nested_fields() -> None:
    trip_plan = build_trip_plan()
    patched = apply_trip_plan_patch(
        trip_plan=trip_plan,
        patch=TripPlanPatch(
            operations=[
                TripPlanPatchOperation(path="city", value="北京"),
                TripPlanPatchOperation(path="days[0].day_index", value=0),
                TripPlanPatchOperation(path="days[0].meals[0].type", value="dinner"),
                TripPlanPatchOperation(path="days[0].meals[0].name", value="北京烤鸭"),
            ]
        ),
    )

    assert patched.city == "北京"
    assert patched.days[0].day_index == 0
    assert patched.days[0].meals[0].type == "dinner"
    assert patched.days[0].meals[0].name == "北京烤鸭"
