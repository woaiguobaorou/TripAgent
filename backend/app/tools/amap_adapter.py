from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

from app.models.internal import HotelCandidate, POICandidate
from app.models.responses import Location, WeatherInfo
from app.tools.mcp_client import MCPClient


class AmapToolAdapter:
    def __init__(self, client: MCPClient) -> None:
        self._client = client

    async def search_pois(
        self,
        *,
        city: str,
        keywords: list[str],
        limit: int,
        trace_id: str | None = None,
    ) -> list[POICandidate]:
        candidate_ids: list[str] = []
        seen_ids: set[str] = set()
        for keyword in keywords[:3]:
            response = await self._client.call_tool(
                "maps_text_search",
                {
                    "keywords": keyword,
                    "city": city,
                },
                trace_id=trace_id,
            )
            for item in response.get("pois", []):
                item_id = item.get("id")
                if not item_id or item_id in seen_ids:
                    continue
                seen_ids.add(item_id)
                candidate_ids.append(item_id)
                if len(candidate_ids) >= max(limit * 2, limit):
                    break
            if len(candidate_ids) >= max(limit * 2, limit):
                break

        details = await asyncio.gather(
            *(self._fetch_detail(item_id, trace_id=trace_id) for item_id in candidate_ids[:limit]),
            return_exceptions=True,
        )
        parsed: list[POICandidate] = []
        for detail in details:
            if isinstance(detail, Exception) or detail is None:
                continue
            try:
                parsed.append(self._parse_poi_detail(detail))
            except ValueError:
                continue
        return parsed

    async def weather_forecast(
        self,
        *,
        city: str,
        start_date: date,
        end_date: date,
        trace_id: str | None = None,
    ) -> list[WeatherInfo]:
        response = await self._client.call_tool("maps_weather", {"city": city}, trace_id=trace_id)
        items = response.get("forecasts", [])
        forecasts = [self._parse_weather(item) for item in items]
        return [item for item in forecasts if start_date <= item.date <= end_date]

    async def search_hotels(
        self,
        *,
        city: str,
        keywords: list[str],
        accommodation: str,
        limit: int,
        trace_id: str | None = None,
    ) -> list[HotelCandidate]:
        search_keyword = self._build_hotel_keyword(keywords=keywords, accommodation=accommodation)
        response = await self._client.call_tool(
            "maps_text_search",
            {
                "keywords": search_keyword,
                "city": city,
            },
            trace_id=trace_id,
        )
        hotel_ids = [item["id"] for item in response.get("pois", []) if item.get("id")][:limit]
        details = await asyncio.gather(
            *(self._fetch_detail(item_id, trace_id=trace_id) for item_id in hotel_ids),
            return_exceptions=True,
        )
        parsed: list[HotelCandidate] = []
        for detail in details:
            if isinstance(detail, Exception) or detail is None:
                continue
            try:
                parsed.append(self._parse_hotel_detail(detail, accommodation=accommodation))
            except (KeyError, ValueError):
                continue
        return parsed

    async def _fetch_detail(self, item_id: str, *, trace_id: str | None = None) -> dict[str, Any] | None:
        response = await self._client.call_tool("maps_search_detail", {"id": item_id}, trace_id=trace_id)
        for key in ("poi", "hotel", "detail", "data"):
            if isinstance(response.get(key), dict):
                return response[key]
        for key in ("pois", "hotels", "details"):
            items = response.get(key)
            if isinstance(items, list) and items and isinstance(items[0], dict):
                return items[0]
        return response or None

    @staticmethod
    def _build_hotel_keyword(*, keywords: list[str], accommodation: str) -> str:
        joined_keywords = " ".join(keywords).strip()
        if accommodation == "民宿":
            return joined_keywords or "民宿"
        if accommodation == "豪华酒店":
            return joined_keywords or "豪华酒店"
        if accommodation == "舒适型酒店":
            return joined_keywords or "舒适型酒店"
        return joined_keywords or "经济型酒店"

    @staticmethod
    def _parse_poi_detail(item: dict[str, Any]) -> POICandidate:
        location = try_parse_location(item.get("location"))
        if location is None:
            raise ValueError("POI detail does not contain a valid location.")
        longitude, latitude = location
        category = extract_primary_category(item.get("type"))
        rating = try_float(item.get("rating"))
        parsed = {
            "id": item.get("id"),
            "name": item["name"],
            "address": item.get("address") or "",
            "location": Location(longitude=longitude, latitude=latitude),
            "description": build_poi_description(item),
            "category": category,
            "rating": rating,
            "ticket_price": None,
            "visit_duration": infer_visit_duration(item.get("type")),
        }
        return POICandidate.model_validate(parsed)

    @staticmethod
    def _parse_hotel_detail(item: dict[str, Any], *, accommodation: str) -> HotelCandidate:
        hotel_name = item.get("name")
        if not hotel_name:
            raise ValueError("Hotel detail does not contain a valid name.")
        location = try_parse_location(item.get("location"))
        price = try_int(first_or_none(item.get("lowest_price")))
        rating = item.get("rating") or ""
        hotel_type = map_hotel_type(item.get("type"), accommodation=accommodation)
        return HotelCandidate.model_validate(
            {
                "name": hotel_name,
                "address": item.get("address") or "",
                "location": Location(longitude=location[0], latitude=location[1]) if location is not None else None,
                "price_range": infer_price_range(price, hotel_type=hotel_type),
                "rating": rating or "暂无",
                "distance": item.get("business_area") or f"{item.get('city', '')}核心区域",
                "type": hotel_type,
                "estimated_cost": price,
            }
        )

    @staticmethod
    def _parse_weather(item: dict[str, Any]) -> WeatherInfo:
        return WeatherInfo.model_validate(
            {
                "date": item["date"],
                "day_weather": item.get("dayweather") or "",
                "night_weather": item.get("nightweather") or "",
                "day_temp": try_int(item.get("daytemp_float") or item.get("daytemp")) or 0,
                "night_temp": try_int(item.get("nighttemp_float") or item.get("nighttemp")) or 0,
                "wind_direction": item.get("daywind") or item.get("nightwind") or "",
                "wind_power": normalize_wind_power(item.get("daypower") or item.get("nightpower") or ""),
            }
        )


def parse_location(raw_location: str) -> tuple[float, float]:
    longitude_str, latitude_str = raw_location.split(",", 1)
    return float(longitude_str), float(latitude_str)


def try_parse_location(raw_location: Any) -> tuple[float, float] | None:
    if isinstance(raw_location, str) and "," in raw_location:
        try:
            return parse_location(raw_location)
        except ValueError:
            return None
    if isinstance(raw_location, dict):
        longitude = try_float(raw_location.get("longitude") or raw_location.get("lng"))
        latitude = try_float(raw_location.get("latitude") or raw_location.get("lat"))
        if longitude is not None and latitude is not None:
            return longitude, latitude
    if isinstance(raw_location, (list, tuple)) and len(raw_location) >= 2:
        longitude = try_float(raw_location[0])
        latitude = try_float(raw_location[1])
        if longitude is not None and latitude is not None:
            return longitude, latitude
    return None


def build_poi_description(item: dict[str, Any]) -> str:
    fragments = [
        item.get("type"),
        item.get("alias"),
        item.get("opentime2"),
    ]
    text = "；".join(str(part) for part in fragments if part and part != [])
    return text or f"{item.get('name', '')}，适合作为城市行程中的重点站点。"


def infer_visit_duration(type_text: str | None) -> int:
    text = type_text or ""
    if "博物馆" in text or "世界遗产" in text:
        return 180
    if "风景名胜" in text:
        return 150
    return 120


def extract_primary_category(type_text: str | None) -> str | None:
    if not type_text:
        return None
    return str(type_text).split("|", 1)[0]


def map_hotel_type(type_text: str | None, *, accommodation: str) -> str:
    text = type_text or ""
    if "民宿" in text:
        return "民宿"
    if "豪华" in text or "五星" in text:
        return "豪华酒店"
    if "经济型" in text:
        return "经济型酒店"
    if "宾馆酒店" in text or "酒店" in text:
        return accommodation
    return accommodation


def infer_price_range(price: int | None, *, hotel_type: str) -> str:
    if price is not None:
        upper = max(price + 150, price)
        return f"{price}-{upper}元"
    default_ranges = {
        "经济型酒店": "200-350元",
        "舒适型酒店": "300-500元",
        "豪华酒店": "700-1200元",
        "民宿": "250-450元",
    }
    return default_ranges.get(hotel_type, "300-500元")


def normalize_wind_power(value: str) -> str:
    return f"{value}级" if value and "级" not in value else value


def first_or_none(value: Any) -> Any:
    if isinstance(value, list):
        return value[0] if value else None
    return value


def try_float(value: Any) -> float | None:
    if value in (None, "", []):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def try_int(value: Any) -> int | None:
    if value in (None, "", []):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None
