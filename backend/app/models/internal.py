from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.exceptions import ErrorCode
from app.models.responses import Hotel, Location, WeatherInfo


class PlanningDayBrief(BaseModel):
    date: date
    day_index: int = Field(default=0, ge=0)
    theme: str
    keywords: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def normalize_day_index(cls, value: Any) -> Any:
        if isinstance(value, dict) and "day_index" not in value and "day" in value:
            normalized = dict(value)
            normalized["day_index"] = max(int(normalized["day"]) - 1, 0)
            return normalized
        return value


# Internal models 只在后端链路内部流转，用于隔离前端契约与 Agent/工具中间态。
class PlanningBrief(BaseModel):
    city: str = ""
    overall_suggestions: str = ""
    transportation_notes: str = ""
    poi_search_keywords: list[str] = Field(default_factory=list)
    hotel_search_keywords: list[str] = Field(default_factory=list)
    meal_guidance: list[str] = Field(default_factory=list)
    daily_plan: list[PlanningDayBrief] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def unwrap_summary_shape(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value

        normalized = dict(value)
        for wrapper_key in ("planning_brief", "brief"):
            wrapped = normalized.pop(wrapper_key, None)
            if isinstance(wrapped, dict):
                merged = dict(wrapped)
                for key, item in normalized.items():
                    merged.setdefault(key, item)
                normalized = merged

        summary = normalized.pop("plan_summary", None)
        if isinstance(summary, dict):
            merged = dict(summary)
            for key, item in normalized.items():
                merged.setdefault(key, item)
            normalized = merged

        if "daily_plan" not in normalized:
            if isinstance(normalized.get("days"), list):
                normalized["daily_plan"] = normalized["days"]
            elif isinstance(normalized.get("itinerary"), list):
                normalized["daily_plan"] = normalized["itinerary"]
        if isinstance(normalized.get("daily_plan"), list):
            normalized["daily_plan"] = normalize_daily_plan_entries(normalized["daily_plan"])

        if not normalized.get("poi_search_keywords"):
            normalized["poi_search_keywords"] = collect_day_keywords(normalized.get("daily_plan"))

        return normalized

    @field_validator("overall_suggestions", "transportation_notes", mode="before")
    @classmethod
    def normalize_text_fields(cls, value: Any) -> Any:
        if isinstance(value, list):
            return "；".join(str(item) for item in value if item not in ("", None))
        if isinstance(value, dict):
            flattened = flatten_mapping_values(value)
            return "；".join(flattened)
        return value

    @field_validator("poi_search_keywords", "hotel_search_keywords", "meal_guidance", mode="before")
    @classmethod
    def normalize_keyword_fields(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return flatten_mapping_values(value)
        if isinstance(value, str):
            return [value]
        return value


class POICandidate(BaseModel):
    id: str | None = None
    name: str
    address: str
    location: Location
    description: str
    category: str | None = None
    rating: float | None = None
    ticket_price: int | None = None
    visit_duration: int = Field(default=120, ge=1)


class HotelCandidate(Hotel):
    pass


class POISearchPlan(BaseModel):
    keywords: list[str] = Field(min_length=1, max_length=8)

    @model_validator(mode="before")
    @classmethod
    def unwrap_aliases(cls, value: Any) -> Any:
        if isinstance(value, dict) and "keywords" not in value:
            for key in ("search_keywords", "queries", "query_keywords"):
                if key in value:
                    normalized = dict(value)
                    normalized["keywords"] = normalized.pop(key)
                    return normalized
        return value

    @field_validator("keywords", mode="before")
    @classmethod
    def normalize_keywords(cls, value: Any) -> Any:
        return normalize_keyword_list(value)


class HotelSearchPlan(BaseModel):
    keywords: list[str] = Field(min_length=1, max_length=6)

    @model_validator(mode="before")
    @classmethod
    def unwrap_aliases(cls, value: Any) -> Any:
        if isinstance(value, dict) and "keywords" not in value:
            for key in ("search_keywords", "queries", "query_keywords"):
                if key in value:
                    normalized = dict(value)
                    normalized["keywords"] = normalized.pop(key)
                    return normalized
        return value

    @field_validator("keywords", mode="before")
    @classmethod
    def normalize_keywords(cls, value: Any) -> Any:
        return normalize_keyword_list(value)


class UserProfileMemory(BaseModel):
    user_id: str
    transportation: str | None = None
    accommodation: str | None = None
    preferences: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ValidationIssue(BaseModel):
    path: str
    message: str


class ValidationReport(BaseModel):
    success: bool
    issues: list[ValidationIssue] = Field(default_factory=list)


class TripPlanPatchOperation(BaseModel):
    path: str = Field(min_length=1)
    value: Any = None


class TripPlanPatch(BaseModel):
    operations: list[TripPlanPatchOperation] = Field(default_factory=list, max_length=20)

    @model_validator(mode="before")
    @classmethod
    def unwrap_aliases(cls, value: Any) -> Any:
        if isinstance(value, dict) and "operations" not in value:
            for key in ("patches", "updates", "changes"):
                if key in value:
                    normalized = dict(value)
                    normalized["operations"] = normalized.pop(key)
                    return normalized
        return value


class ExecutionError(BaseModel):
    code: ErrorCode
    message: str
    node: str
    blocking: bool = True
    details: dict[str, Any] = Field(default_factory=dict)


class WeatherDataEnvelope(BaseModel):
    forecasts: list[WeatherInfo] = Field(default_factory=list)


def flatten_mapping_values(value: dict[str, Any]) -> list[str]:
    flattened: list[str] = []
    for item in value.values():
        if isinstance(item, list):
            flattened.extend(str(entry) for entry in item if entry not in ("", None))
        elif item not in ("", None):
            flattened.append(str(item))
    return flattened


def normalize_keyword_list(value: Any) -> Any:
    if isinstance(value, dict):
        return flatten_mapping_values(value)
    if isinstance(value, str):
        return [value]
    return value


def collect_day_keywords(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    keywords: list[str] = []
    seen: set[str] = set()
    for day in value:
        if not isinstance(day, dict):
            continue
        raw_keywords = day.get("keywords")
        if isinstance(raw_keywords, str):
            raw_keywords = [raw_keywords]
        if not isinstance(raw_keywords, list):
            continue
        for keyword in raw_keywords:
            if keyword in ("", None):
                continue
            text = str(keyword)
            if text in seen:
                continue
            seen.add(text)
            keywords.append(text)
    return keywords


def normalize_daily_plan_entries(value: list[Any]) -> list[Any]:
    normalized_days: list[Any] = []
    for index, day in enumerate(value):
        if not isinstance(day, dict):
            normalized_days.append(day)
            continue
        normalized_day = dict(day)
        if "day_index" not in normalized_day:
            if "day" in normalized_day:
                try:
                    normalized_day["day_index"] = max(int(normalized_day["day"]) - 1, 0)
                except (TypeError, ValueError):
                    normalized_day["day_index"] = index
            else:
                normalized_day["day_index"] = index
        normalized_days.append(normalized_day)
    return normalized_days
