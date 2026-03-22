from datetime import date

from app.graph.nodes.validator import validate_trip_plan
from app.models.internal import POICandidate
from app.models.requests import TripRequest
from app.models.responses import Attraction, DayPlan, Location, Meal, TripPlan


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


def build_poi() -> POICandidate:
    return POICandidate(
        name="故宫博物院",
        address="北京市东城区景山前街4号",
        location=Location(longitude=116.397, latitude=39.916),
        description="历史文化地标",
        category="历史文化",
        rating=4.8,
        ticket_price=60,
        visit_duration=180,
    )


def test_validator_accepts_valid_trip_plan() -> None:
    poi = build_poi()
    trip_plan = TripPlan(
        city="北京",
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 1),
        overall_suggestions="错峰出行",
        weather_info=[],
        days=[
            DayPlan(
                date=date(2026, 4, 1),
                day_index=0,
                description="故宫一日游",
                transportation="地铁+步行",
                accommodation="舒适型酒店",
                attractions=[
                    Attraction(
                        name=poi.name,
                        address=poi.address,
                        location=poi.location,
                        visit_duration=poi.visit_duration,
                        description=poi.description,
                    )
                ],
                meals=[Meal(type="lunch", name="北京炸酱面")],
            )
        ],
    )

    report = validate_trip_plan(trip_plan=trip_plan, request=build_request(), poi_candidates=[poi])

    assert report.success is True
    assert report.issues == []


def test_validator_rejects_llm_fabricated_location() -> None:
    poi = build_poi()
    trip_plan = TripPlan(
        city="北京",
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 1),
        overall_suggestions="错峰出行",
        weather_info=[],
        days=[
            DayPlan(
                date=date(2026, 4, 1),
                day_index=0,
                description="故宫一日游",
                transportation="地铁+步行",
                accommodation="舒适型酒店",
                attractions=[
                    Attraction(
                        name=poi.name,
                        address=poi.address,
                        location=Location(longitude=1, latitude=2),
                        visit_duration=poi.visit_duration,
                        description=poi.description,
                    )
                ],
                meals=[Meal(type="lunch", name="北京炸酱面")],
            )
        ],
    )

    report = validate_trip_plan(trip_plan=trip_plan, request=build_request(), poi_candidates=[poi])

    assert report.success is False
    assert report.issues[0].path == "days[0].attractions[0].location"


def test_validator_rejects_missing_meal_type_and_day_fields() -> None:
    poi = build_poi()
    trip_plan = TripPlan(
        city="北京",
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 1),
        overall_suggestions="错峰出行",
        weather_info=[],
        days=[
            DayPlan(
                date=date(2026, 4, 1),
                day_index=0,
                description=None,
                transportation=None,
                accommodation=None,
                attractions=[
                    Attraction(
                        name=poi.name,
                        address=poi.address,
                        location=poi.location,
                        visit_duration=poi.visit_duration,
                        description=poi.description,
                    )
                ],
                meals=[Meal(type=None, name="北京炸酱面")],
            )
        ],
    )

    report = validate_trip_plan(trip_plan=trip_plan, request=build_request(), poi_candidates=[poi])

    assert report.success is False
    paths = {issue.path for issue in report.issues}
    assert "days[0].description" in paths
    assert "days[0].transportation" in paths
    assert "days[0].accommodation" in paths
    assert "days[0].meals[0].type" in paths
