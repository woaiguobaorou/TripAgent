from datetime import date

import pytest

from app.core.exceptions import ValidationFailedError
from app.graph.builder import TripPlanningWorkflow, WorkflowDependencies
from app.memory.profile_memory import ProfileMemoryService
from app.models.internal import (
    HotelCandidate,
    HotelSearchPlan,
    PlanningBrief,
    PlanningDayBrief,
    POICandidate,
    POISearchPlan,
    TripPlanPatch,
    TripPlanPatchOperation,
    UserProfileMemory,
)
from app.models.requests import TripRequest
from app.models.responses import Attraction, DayPlan, Hotel, Location, Meal, TripPlan, WeatherInfo


class ScenarioLLM:
    def __init__(self, *, invalid_repair: bool = False) -> None:
        self.executor_invocations: list[str] = []
        self.invalid_repair = invalid_repair

    async def ainvoke_structured(
        self,
        *,
        system_prompt,
        user_payload,
        output_model,
        callbacks=None,
        metadata=None,
    ):
        _ = system_prompt, callbacks, metadata
        if output_model is PlanningBrief:
            return PlanningBrief(
                city="北京",
                overall_suggestions="穿舒适的鞋",
                transportation_notes="以地铁为主",
                poi_search_keywords=["故宫", "天安门"],
                hotel_search_keywords=["东城区 舒适型酒店"],
                meal_guidance=["北京菜"],
                daily_plan=[
                    PlanningDayBrief(
                        date=date(2026, 4, 1),
                        day_index=0,
                        theme="中轴线文化游",
                        keywords=["故宫", "天安门"],
                    )
                ],
            )
        if output_model is POISearchPlan:
            self.executor_invocations.append("poi")
            return POISearchPlan(keywords=["故宫博物院", "天安门广场"])
        if output_model is HotelSearchPlan:
            self.executor_invocations.append("hotel")
            return HotelSearchPlan(keywords=["东城区 舒适型酒店", "故宫附近 经济型酒店"])
        if output_model is TripPlan:
            if self.invalid_repair:
                return build_invalid_trip_plan(user_payload["poi_candidates"][0])
            return build_valid_trip_plan(user_payload)
        if output_model is TripPlanPatch:
            if self.invalid_repair:
                return TripPlanPatch(operations=[])
            return TripPlanPatch(
                operations=[
                    TripPlanPatchOperation(path="days[0].meals[0].type", value="lunch"),
                    TripPlanPatchOperation(path="days[0].meals[0].name", value="老北京炸酱面"),
                ]
            )
        raise AssertionError(f"Unexpected output model: {output_model}")


class ScenarioLLMFactory:
    def __init__(self, *, invalid_repair: bool = False) -> None:
        self.shared = ScenarioLLM(invalid_repair=invalid_repair)
        self.created_roles: list[str] = []

    def create(self, role: str):
        self.created_roles.append(role)
        return self.shared


class ScenarioAmapAdapter:
    def __init__(
        self,
        *,
        fail_poi: bool = False,
        fail_weather: bool = False,
        fail_hotel: bool = False,
    ) -> None:
        self.fail_poi = fail_poi
        self.fail_weather = fail_weather
        self.fail_hotel = fail_hotel

    async def search_pois(self, *, city: str, keywords: list[str], limit: int, trace_id: str | None = None):
        _ = city, keywords, limit, trace_id
        if self.fail_poi:
            raise RuntimeError("poi failed")
        return [
            POICandidate(
                name="故宫博物院",
                address="北京市东城区景山前街4号",
                location=Location(longitude=116.397, latitude=39.916),
                description="历史文化地标",
                category="历史文化",
                rating=4.8,
                ticket_price=60,
                visit_duration=180,
            )
        ]

    async def weather_forecast(
        self,
        *,
        city: str,
        start_date: date,
        end_date: date,
        trace_id: str | None = None,
    ):
        _ = city, start_date, end_date, trace_id
        if self.fail_weather:
            raise RuntimeError("weather failed")
        return [
            WeatherInfo(
                date=date(2026, 4, 1),
                day_weather="晴",
                night_weather="多云",
                day_temp=22,
                night_temp=10,
                wind_direction="北",
                wind_power="≤3级",
            )
        ]

    async def search_hotels(
        self,
        *,
        city: str,
        keywords: list[str],
        accommodation: str,
        limit: int,
        trace_id: str | None = None,
    ):
        _ = city, keywords, accommodation, limit, trace_id
        if self.fail_hotel:
            raise RuntimeError("hotel failed")
        return [
            HotelCandidate(
                name="东城舒适酒店",
                address="北京市东城区示例路1号",
                location=Location(longitude=116.404, latitude=39.915),
                price_range="300-500元",
                rating="4.5",
                distance="距故宫2公里",
                type="舒适型酒店",
                estimated_cost=400,
            )
        ]


class InMemoryStore:
    def __init__(self) -> None:
        self._profiles: dict[str, UserProfileMemory] = {}

    async def load_profile(self, user_id: str):
        return self._profiles.get(user_id)

    async def write_profile(self, profile: UserProfileMemory):
        self._profiles[profile.user_id] = profile
        return profile


class DummyObservability:
    def get_callbacks(self):
        return []

    def log_node_output(self, *, trace_id: str, node_name: str, output):
        _ = trace_id, node_name, output

    def node_span(self, **kwargs):
        class _Span:
            async def __aenter__(self_inner):
                return None

            async def __aexit__(self_inner, exc_type, exc, tb):
                return False

        _ = kwargs
        return _Span()


def build_request() -> TripRequest:
    return TripRequest(
        city="北京",
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 1),
        travel_days=1,
        transportation="公共交通",
        accommodation="舒适型酒店",
        preferences=["历史文化"],
        free_text_input="想去看升旗",
    )


def build_workflow(*, llm_factory: ScenarioLLMFactory, amap_adapter: ScenarioAmapAdapter) -> TripPlanningWorkflow:
    return TripPlanningWorkflow(
        WorkflowDependencies(
            llm_factory=llm_factory,
            amap_adapter=amap_adapter,
            memory_service=ProfileMemoryService(InMemoryStore()),
            observability=DummyObservability(),
        )
    )


def build_valid_trip_plan(user_payload: dict) -> TripPlan:
    poi = user_payload["poi_candidates"][0]
    hotel_candidates = user_payload["hotel_candidates"]
    hotel = Hotel.model_validate(hotel_candidates[0]) if hotel_candidates else None
    weather_data = user_payload["weather_data"]
    return TripPlan(
        city="北京",
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 1),
        overall_suggestions="穿舒适的鞋",
        weather_info=[WeatherInfo.model_validate(item) for item in weather_data],
        days=[
            DayPlan(
                date=date(2026, 4, 1),
                day_index=0,
                description="故宫与周边文化游",
                transportation="地铁+步行",
                accommodation="舒适型酒店",
                hotel=hotel,
                attractions=[
                    Attraction(
                        name=poi["name"],
                        address=poi["address"],
                        location=Location.model_validate(poi["location"]),
                        visit_duration=poi["visit_duration"],
                        description=poi["description"],
                        category=poi.get("category"),
                        rating=poi.get("rating"),
                        ticket_price=poi.get("ticket_price"),
                    )
                ],
                meals=[Meal(type="lunch", name="老北京炸酱面", estimated_cost=45)],
            )
        ],
    )


def build_invalid_trip_plan(poi: dict) -> TripPlan:
    return TripPlan(
        city="北京",
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 1),
        overall_suggestions="错峰出行",
        weather_info=[],
        days=[
            DayPlan(
                date=date(2026, 4, 1),
                day_index=2,
                description="故宫一日游",
                transportation="地铁+步行",
                accommodation="舒适型酒店",
                attractions=[
                    Attraction(
                        name=poi["name"],
                        address=poi["address"],
                        location=Location.model_validate(poi["location"]),
                        visit_duration=poi["visit_duration"],
                        description=poi["description"],
                    )
                ],
                meals=[Meal(type=None, name=None)],
            )
        ],
    )


@pytest.mark.asyncio
async def test_trip_planning_workflow_returns_frontend_contract_and_uses_executor_model() -> None:
    llm_factory = ScenarioLLMFactory()
    workflow = build_workflow(llm_factory=llm_factory, amap_adapter=ScenarioAmapAdapter())

    response = await workflow.run(request=build_request(), user_id="user-1", trace_id="trace-1")

    assert response.success is True
    assert response.data is not None
    assert response.data.city == "北京"
    assert response.data.days[0].attractions[0].location.longitude == 116.397
    assert sorted(llm_factory.shared.executor_invocations) == ["hotel", "poi"]


@pytest.mark.asyncio
async def test_weather_executor_failure_degrades_to_empty_weather() -> None:
    workflow = build_workflow(
        llm_factory=ScenarioLLMFactory(),
        amap_adapter=ScenarioAmapAdapter(fail_weather=True),
    )

    response = await workflow.run(request=build_request(), user_id="user-1", trace_id="trace-2")

    assert response.success is True
    assert response.data is not None
    assert response.data.weather_info == []


@pytest.mark.asyncio
async def test_hotel_executor_failure_degrades_to_null_hotel() -> None:
    workflow = build_workflow(
        llm_factory=ScenarioLLMFactory(),
        amap_adapter=ScenarioAmapAdapter(fail_hotel=True),
    )

    response = await workflow.run(request=build_request(), user_id="user-1", trace_id="trace-3")

    assert response.success is True
    assert response.data is not None
    assert response.data.days[0].hotel is None


@pytest.mark.asyncio
async def test_poi_executor_failure_blocks_main_flow() -> None:
    workflow = build_workflow(
        llm_factory=ScenarioLLMFactory(),
        amap_adapter=ScenarioAmapAdapter(fail_poi=True),
    )

    with pytest.raises(RuntimeError, match="poi failed"):
        await workflow.run(request=build_request(), user_id="user-1", trace_id="trace-4")


@pytest.mark.asyncio
async def test_repair_runs_at_most_once_and_then_fails() -> None:
    workflow = build_workflow(
        llm_factory=ScenarioLLMFactory(invalid_repair=True),
        amap_adapter=ScenarioAmapAdapter(),
    )

    with pytest.raises(ValidationFailedError):
        await workflow.run(request=build_request(), user_id="user-1", trace_id="trace-5")
