from __future__ import annotations

from app.models.internal import UserProfileMemory
from app.models.requests import TripRequest
from app.memory.base import MemoryStore


class ProfileMemoryService:
    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    async def load_summary(self, user_id: str) -> dict[str, object]:
        profile = await self._store.load_profile(user_id)
        if profile is None:
            return {}
        return {
            "transportation": profile.transportation,
            "accommodation": profile.accommodation,
            "preferences": profile.preferences,
            "notes": profile.notes,
        }

    async def write_from_request(self, *, user_id: str, request: TripRequest) -> UserProfileMemory:
        profile = UserProfileMemory(
            user_id=user_id,
            transportation=request.transportation,
            accommodation=request.accommodation,
            preferences=list(request.preferences),
            notes=[request.free_text_input] if request.free_text_input else [],
        )
        return await self._store.write_profile(profile)
