from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.llm import StructuredLLMClient
from app.core.observability import ObservabilityService
from app.graph.state import TripPlanningState
from app.models.internal import POICandidate
from app.models.responses import TripPlan


PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "composer" / "system.md"
SHARED_PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "shared" / "travel_domain.md"


class ComposerNode:
    def __init__(self, llm: StructuredLLMClient, observability: ObservabilityService) -> None:
        self._llm = llm
        self._observability = observability
        self._system_prompt = self._load_prompt()

    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        # composer 只消费已经收集到的事实集，不能自行扩展新的事实来源。
        payload = build_composer_payload(state)
        async with self._observability.node_span(
            trace_id=state["trace_id"],
            node_name="composer",
            payload={"poi_count": len(state.get("poi_candidates", []))},
        ):
            trip_plan = await self._llm.ainvoke_structured(
                system_prompt=self._system_prompt,
                user_payload=payload,
                output_model=TripPlan,
                callbacks=self._observability.get_callbacks(),
                metadata={"trace_id": state["trace_id"], "node_name": "composer"},
            )
        trip_plan = enrich_trip_plan_from_candidates(
            trip_plan=trip_plan,
            poi_candidates=state.get("poi_candidates", []),
        )
        self._observability.log_node_output(
            trace_id=state["trace_id"],
            node_name="composer",
            output={
                "city": trip_plan.city,
                "day_count": len(trip_plan.days),
                "weather_count": len(trip_plan.weather_info),
            },
        )
        return {"trip_plan": trip_plan}

    def _load_prompt(self) -> str:
        composer_prompt = PROMPT_PATH.read_text(encoding="utf-8").strip()
        shared_prompt = SHARED_PROMPT_PATH.read_text(encoding="utf-8").strip()
        return f"{shared_prompt}\n\n{composer_prompt}"


def enrich_trip_plan_from_candidates(*, trip_plan: TripPlan, poi_candidates: list[POICandidate]) -> TripPlan:
    updated_days = []
    for day in trip_plan.days:
        updated_attractions = []
        for attraction in day.attractions:
            candidate = match_poi_candidate(attraction.name, poi_candidates)
            if candidate is None:
                updated_attractions.append(attraction)
                continue
            updated_attractions.append(
                attraction.model_copy(
                    update={
                        "name": candidate.name,
                        "address": attraction.address or candidate.address,
                        "location": attraction.location or candidate.location,
                        "description": attraction.description or candidate.description,
                        "category": attraction.category or candidate.category,
                        "rating": attraction.rating if attraction.rating is not None else candidate.rating,
                        "ticket_price": attraction.ticket_price if attraction.ticket_price is not None else candidate.ticket_price,
                    }
                )
            )
        updated_days.append(day.model_copy(update={"attractions": updated_attractions}))
    updated_plan = trip_plan.model_copy(update={"days": updated_days})
    return normalize_trip_plan_computed_fields(updated_plan)


def match_poi_candidate(name: str, poi_candidates: list[POICandidate]) -> POICandidate | None:
    for candidate in poi_candidates:
        if candidate.name == name:
            return candidate
    for candidate in poi_candidates:
        if name in candidate.name or candidate.name in name:
            return candidate
    return None


def build_composer_payload(state: TripPlanningState) -> dict[str, Any]:
    request = state["request"]
    planning_brief = state["planning_brief"]
    poi_candidates = select_relevant_poi_candidates(
        planning_brief_keywords=collect_brief_keywords(planning_brief),
        poi_candidates=state.get("poi_candidates", []),
        limit=max(request.travel_days * 3, 6),
    )
    hotel_candidates = state.get("hotel_candidates", [])[: max(min(request.travel_days, 2), 1)]
    weather_data = [
        weather
        for weather in state.get("weather_data", [])
        if request.start_date <= weather.date <= request.end_date
    ]
    return {
        "request": {
            "city": request.city,
            "start_date": request.start_date,
            "end_date": request.end_date,
            "travel_days": request.travel_days,
            "transportation": request.transportation,
            "accommodation": request.accommodation,
            "preferences": request.preferences,
            "free_text_input": request.free_text_input,
        },
        "planning_brief": {
            "city": planning_brief.city,
            "overall_suggestions": planning_brief.overall_suggestions,
            "transportation_notes": planning_brief.transportation_notes,
            "poi_search_keywords": planning_brief.poi_search_keywords[:6],
            "hotel_search_keywords": planning_brief.hotel_search_keywords[:4],
            "meal_guidance": planning_brief.meal_guidance[:4],
            "daily_plan": [
                {
                    "date": day.date,
                    "day_index": day.day_index,
                    "theme": day.theme,
                    "keywords": day.keywords[:4],
                }
                for day in planning_brief.daily_plan
            ],
        },
        "poi_candidates": [
            {
                "name": candidate.name,
                "address": candidate.address,
                "location": candidate.location.model_dump(mode="json"),
                "description": truncate_text(candidate.description, 120),
                "category": candidate.category,
                "rating": candidate.rating,
                "ticket_price": candidate.ticket_price,
                "visit_duration": candidate.visit_duration,
            }
            for candidate in poi_candidates
        ],
        "hotel_candidates": [
            {
                "name": candidate.name,
                "address": candidate.address,
                "location": candidate.location.model_dump(mode="json") if candidate.location else None,
                "price_range": candidate.price_range,
                "rating": candidate.rating,
                "distance": candidate.distance,
                "type": candidate.type,
                "estimated_cost": candidate.estimated_cost,
            }
            for candidate in hotel_candidates
        ],
        "weather_data": [
            {
                "date": weather.date,
                "day_weather": weather.day_weather,
                "night_weather": weather.night_weather,
                "day_temp": weather.day_temp,
                "night_temp": weather.night_temp,
                "wind_direction": weather.wind_direction,
                "wind_power": weather.wind_power,
            }
            for weather in weather_data
        ],
    }


def collect_brief_keywords(planning_brief) -> list[str]:
    keywords: list[str] = []
    seen: set[str] = set()
    for keyword in planning_brief.poi_search_keywords:
        if keyword and keyword not in seen:
            seen.add(keyword)
            keywords.append(keyword)
    for day in planning_brief.daily_plan:
        for keyword in day.keywords:
            if keyword and keyword not in seen:
                seen.add(keyword)
                keywords.append(keyword)
    return keywords


def select_relevant_poi_candidates(
    *,
    planning_brief_keywords: list[str],
    poi_candidates: list[POICandidate],
    limit: int,
) -> list[POICandidate]:
    if len(poi_candidates) <= limit:
        return poi_candidates
    normalized_keywords = [keyword.strip() for keyword in planning_brief_keywords if keyword.strip()]
    ranked = sorted(
        poi_candidates,
        key=lambda candidate: (
            -score_candidate(candidate, normalized_keywords),
            candidate.name,
        ),
    )
    return ranked[:limit]


def score_candidate(candidate: POICandidate, keywords: list[str]) -> int:
    score = 0
    for keyword in keywords:
        if keyword == candidate.name:
            score += 4
        elif keyword in candidate.name or candidate.name in keyword:
            score += 2
        elif keyword in candidate.description:
            score += 1
    return score


def truncate_text(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return f"{value[:limit]}..."


def normalize_trip_plan_computed_fields(trip_plan: TripPlan) -> TripPlan:
    normalized_days = [
        day.model_copy(update={"day_index": index})
        for index, day in enumerate(trip_plan.days)
    ]
    budget = trip_plan.budget
    if budget is not None:
        computed_total = (
            budget.total_attractions
            + budget.total_hotels
            + budget.total_meals
            + budget.total_transportation
        )
        budget = budget.model_copy(update={"total": computed_total})
    return trip_plan.model_copy(update={"days": normalized_days, "budget": budget})
