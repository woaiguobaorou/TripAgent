from datetime import date

import pytest

from app.memory.backends.json_backend import JsonMemoryBackend
from app.memory.profile_memory import ProfileMemoryService
from app.models.requests import TripRequest


@pytest.mark.asyncio
async def test_json_memory_backend_round_trip(tmp_path) -> None:
    backend = JsonMemoryBackend(tmp_path / "profiles.json")
    service = ProfileMemoryService(backend)

    await service.write_from_request(
        user_id="user-1",
        request=TripRequest(
            city="北京",
            start_date=date(2026, 4, 1),
            end_date=date(2026, 4, 1),
            travel_days=1,
            transportation="公共交通",
            accommodation="舒适型酒店",
            preferences=["历史文化"],
            free_text_input="想去看升旗",
        ),
    )

    summary = await service.load_summary("user-1")

    assert summary["transportation"] == "公共交通"
    assert summary["preferences"] == ["历史文化"]
