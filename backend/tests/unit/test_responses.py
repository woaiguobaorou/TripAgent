from datetime import date

from app.models.responses import DayPlan, Meal, TripPlan, WeatherInfo


def test_trip_plan_keeps_wrapper_unwrap_without_request_backfill() -> None:
    trip_plan = TripPlan.model_validate(
        {
            "trip_plan": {
                "days": [],
                "weather_info": [],
            },
            "request": {
                "city": "北京",
                "start_date": "2026-04-01",
                "end_date": "2026-04-01",
            },
        }
    )

    assert trip_plan.city is None
    assert trip_plan.start_date is None
    assert trip_plan.end_date is None


def test_meal_missing_name_stays_missing_for_validator() -> None:
    meal = Meal.model_validate({"type": "lunch", "description": "午餐推荐炸酱面"})
    assert meal.name is None


def test_day_plan_keeps_safe_transport_alias_mapping() -> None:
    day_plan = DayPlan.model_validate(
        {
            "date": date(2026, 4, 1),
            "day_index": 0,
            "transport": "地铁+步行",
            "meals": [],
            "attractions": [],
        }
    )

    assert day_plan.transportation == "地铁+步行"


def test_weather_info_keeps_safe_provider_compatibility_parsing() -> None:
    weather = WeatherInfo.model_validate(
        {
            "date": "2026-04-01",
            "dayweather": "晴",
            "nightweather": "多云",
            "day_temp": "11℃",
            "night_temp": "5℃",
            "wind": "南风4级",
        }
    )

    assert weather.day_temp == 11
    assert weather.night_temp == 5
    assert weather.wind_direction == "南"
    assert weather.wind_power == "4级"
