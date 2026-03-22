from __future__ import annotations

from datetime import date
from typing import Literal
import re

from pydantic import BaseModel, Field, field_validator, model_validator


class Location(BaseModel):
    longitude: float
    latitude: float


# 以下响应模型是前端结果页的直接渲染契约，字段命名不做二次包装。
class Attraction(BaseModel):
    name: str
    address: str | None = None
    location: Location | None = None
    visit_duration: int = Field(default=120, ge=1)
    description: str | None = None
    category: str | None = None
    rating: float | None = None
    image_url: str | None = None
    ticket_price: int | None = None

    @field_validator("name", "address", "description", mode="before")
    @classmethod
    def normalize_text_fields(cls, value):
        if isinstance(value, list):
            return "；".join(str(item) for item in value if item not in ("", None))
        return value

    @field_validator("ticket_price", mode="before")
    @classmethod
    def normalize_ticket_price(cls, value):
        return parse_number_like_value(value)

    @field_validator("visit_duration", mode="before")
    @classmethod
    def normalize_visit_duration(cls, value):
        return parse_number_like_value(value) or 120


class Meal(BaseModel):
    type: Literal["breakfast", "lunch", "dinner", "snack"] | None = None
    name: str | None = None
    address: str | None = None
    location: Location | None = None
    description: str | None = None
    estimated_cost: int | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_shape(cls, value):
        if isinstance(value, dict):
            normalized = dict(value)
            if isinstance(normalized.get("location"), str):
                normalized.setdefault("address", normalized["location"])
                normalized["location"] = None
            return normalized
        return value

    @field_validator("type", mode="before")
    @classmethod
    def normalize_type(cls, value):
        mapping = {
            "早餐": "breakfast",
            "早饭": "breakfast",
            "午餐": "lunch",
            "中餐": "lunch",
            "晚餐": "dinner",
            "晚饭": "dinner",
            "小吃": "snack",
            "加餐": "snack",
        }
        if value in mapping:
            return mapping[value]
        return value

    @field_validator("estimated_cost", mode="before")
    @classmethod
    def normalize_estimated_cost(cls, value):
        return parse_number_like_value(value)


class Hotel(BaseModel):
    name: str
    address: str
    location: Location | None = None
    price_range: str = "300-500元"
    rating: str = "暂无"
    distance: str = ""
    type: str = ""
    estimated_cost: int | None = None

    @field_validator("name", "address", "price_range", "rating", "distance", "type", mode="before")
    @classmethod
    def normalize_text_fields(cls, value):
        if isinstance(value, list):
            return "；".join(str(item) for item in value if item not in ("", None))
        return value

    @field_validator("estimated_cost", mode="before")
    @classmethod
    def normalize_estimated_cost(cls, value):
        return parse_number_like_value(value)


class Budget(BaseModel):
    total_attractions: int = 0
    total_hotels: int = 0
    total_meals: int = 0
    total_transportation: int = 0
    total: int = 0

    @field_validator(
        "total_attractions",
        "total_hotels",
        "total_meals",
        "total_transportation",
        "total",
        mode="before",
    )
    @classmethod
    def normalize_budget_values(cls, value):
        return parse_number_like_value(value) or 0


class DayPlan(BaseModel):
    date: date
    day_index: int = Field(ge=0)
    description: str | None = None
    transportation: str | None = None
    accommodation: str | None = None
    hotel: Hotel | None = None
    attractions: list[Attraction] = Field(default_factory=list)
    meals: list[Meal] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def normalize_day_index(cls, value):
        if isinstance(value, dict):
            normalized = dict(value)
            if "day_index" not in normalized and "day" in normalized:
                normalized["day_index"] = max(int(normalized["day"]) - 1, 0)
            if not normalized.get("transportation"):
                normalized["transportation"] = normalized.get("transport") or normalized.get("traffic") or ""
            return normalized
        return value

    @field_validator("description", "transportation", "accommodation", mode="before")
    @classmethod
    def normalize_text_fields(cls, value):
        if isinstance(value, list):
            return "；".join(str(item) for item in value if item not in ("", None))
        return value


class WeatherInfo(BaseModel):
    date: date
    day_weather: str
    night_weather: str
    day_temp: int
    night_temp: int
    wind_direction: str
    wind_power: str

    @model_validator(mode="before")
    @classmethod
    def normalize_shape(cls, value):
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        if "day_weather" not in normalized and "dayweather" in normalized:
            normalized["day_weather"] = normalized["dayweather"]
        if "night_weather" not in normalized and "nightweather" in normalized:
            normalized["night_weather"] = normalized["nightweather"]
        if ("wind_direction" not in normalized or "wind_power" not in normalized) and normalized.get("wind"):
            wind_text = str(normalized["wind"])
            if "风" in wind_text:
                direction, _, power = wind_text.partition("风")
                normalized.setdefault("wind_direction", direction)
                normalized.setdefault("wind_power", power or wind_text)
            else:
                normalized.setdefault("wind_direction", wind_text)
                normalized.setdefault("wind_power", wind_text)
        return normalized

    @field_validator("day_temp", "night_temp", mode="before")
    @classmethod
    def normalize_temp(cls, value):
        return parse_number_like_value(value)


class TripPlan(BaseModel):
    city: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    overall_suggestions: str | None = None
    budget: Budget | None = None
    weather_info: list[WeatherInfo] = Field(default_factory=list)
    days: list[DayPlan] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def unwrap_plan_shape(cls, value):
        if not isinstance(value, dict):
            return value

        normalized = dict(value)
        for wrapper_key in ("trip_plan", "plan", "data"):
            wrapped = normalized.pop(wrapper_key, None)
            if isinstance(wrapped, dict):
                merged = dict(wrapped)
                for key, item in normalized.items():
                    merged.setdefault(key, item)
                normalized = merged

        if "days" not in normalized:
            if isinstance(normalized.get("daily_plan"), list):
                normalized["days"] = normalized["daily_plan"]
            elif isinstance(normalized.get("itinerary"), list):
                normalized["days"] = normalized["itinerary"]

        if "weather_info" not in normalized and isinstance(normalized.get("weather_data"), list):
            normalized["weather_info"] = normalized["weather_data"]

        days = normalized.get("days")
        if isinstance(days, list):
            day_indexes = [
                item.get("day_index")
                for item in days
                if isinstance(item, dict) and isinstance(item.get("day_index"), int)
            ]
            if day_indexes and 0 not in day_indexes and min(day_indexes) >= 1:
                adjusted_days = []
                for item in days:
                    if isinstance(item, dict) and isinstance(item.get("day_index"), int):
                        adjusted = dict(item)
                        adjusted["day_index"] = max(adjusted["day_index"] - 1, 0)
                        adjusted_days.append(adjusted)
                    else:
                        adjusted_days.append(item)
                normalized["days"] = adjusted_days

        return normalized

    @field_validator("overall_suggestions", mode="before")
    @classmethod
    def normalize_overall_suggestions(cls, value):
        if isinstance(value, list):
            return "；".join(str(item) for item in value if item not in ("", None))
        return value


def parse_number_like_value(value):
    if value in ("", None, []):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    matches = re.findall(r"\d+(?:\.\d+)?", str(value))
    if not matches:
        return None
    return int(float(matches[0]))


class TripPlanResponse(BaseModel):
    success: bool
    message: str
    data: TripPlan | None = None


class PoiPhotoData(BaseModel):
    photo_url: str | None = None


class PoiPhotoResponse(BaseModel):
    success: bool
    data: PoiPhotoData
