from datetime import date

import pytest
from pydantic import ValidationError

from app.models.requests import TripRequest


def test_trip_request_accepts_valid_payload() -> None:
    request = TripRequest(
        city="北京",
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 3),
        travel_days=3,
        transportation="公共交通",
        accommodation="舒适型酒店",
        preferences=["历史文化", "美食"],
        free_text_input="想去看升旗",
    )
    assert request.travel_days == 3


def test_trip_request_rejects_mismatched_travel_days() -> None:
    with pytest.raises(ValidationError):
        TripRequest(
            city="北京",
            start_date=date(2026, 4, 1),
            end_date=date(2026, 4, 3),
            travel_days=2,
            transportation="公共交通",
            accommodation="舒适型酒店",
            preferences=["历史文化"],
            free_text_input="",
        )
