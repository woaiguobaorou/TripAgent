from datetime import date

from fastapi.testclient import TestClient

from app.api.dependencies import get_trip_workflow
from app.main import app
from app.models.responses import DayPlan, Location, Meal, TripPlan, TripPlanResponse


class FakeWorkflow:
    async def run(self, *, request, user_id: str, trace_id: str) -> TripPlanResponse:
        _ = request, user_id, trace_id
        return TripPlanResponse(
            success=True,
            message="旅行计划生成成功",
            data=TripPlan(
                city="北京",
                start_date=date(2026, 4, 1),
                end_date=date(2026, 4, 1),
                overall_suggestions="穿舒适的鞋",
                weather_info=[],
                days=[
                    DayPlan(
                        date=date(2026, 4, 1),
                        day_index=0,
                        description="示例行程",
                        transportation="地铁+步行",
                        accommodation="舒适型酒店",
                        attractions=[
                            {
                                "name": "故宫博物院",
                                "address": "北京市东城区景山前街4号",
                                "location": Location(longitude=116.397, latitude=39.916),
                                "visit_duration": 180,
                                "description": "历史文化地标",
                            }
                        ],
                        meals=[Meal(type="lunch", name="老北京炸酱面")],
                    )
                ],
            ),
        )


def test_trip_plan_endpoint_returns_response() -> None:
    app.dependency_overrides[get_trip_workflow] = lambda: FakeWorkflow()
    client = TestClient(app)

    response = client.post(
        "/api/trip/plan",
        json={
            "city": "北京",
            "start_date": "2026-04-01",
            "end_date": "2026-04-01",
            "travel_days": 1,
            "transportation": "公共交通",
            "accommodation": "舒适型酒店",
            "preferences": ["历史文化"],
            "free_text_input": "想去看升旗",
        },
    )

    app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["city"] == "北京"
