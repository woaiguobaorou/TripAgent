from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator


# 这些枚举值必须与前端表单和 PLAN.md 中的契约保持一致。
TransportationMode = Literal["公共交通", "自驾", "步行", "混合"]
AccommodationType = Literal["经济型酒店", "舒适型酒店", "豪华酒店", "民宿"]
PreferenceType = Literal["历史文化", "自然风光", "美食", "购物", "艺术", "休闲"]


class TripRequest(BaseModel):
    city: str = Field(min_length=1)
    start_date: date
    end_date: date
    travel_days: int = Field(ge=1, le=30)
    transportation: TransportationMode
    accommodation: AccommodationType
    preferences: list[PreferenceType] = Field(default_factory=list)
    free_text_input: str = ""

    @model_validator(mode="after")
    def validate_dates(self) -> "TripRequest":
        # 前端会直接依赖 travel_days，因此这里提前兜住日期范围与天数不一致的情况。
        delta_days = (self.end_date - self.start_date).days + 1
        if delta_days <= 0:
            raise ValueError("end_date must be greater than or equal to start_date")
        if delta_days != self.travel_days:
            raise ValueError("travel_days must match the inclusive date range")
        return self
