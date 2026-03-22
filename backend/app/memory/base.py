from __future__ import annotations

from typing import Protocol

from app.models.internal import UserProfileMemory


class MemoryStore(Protocol):
    async def load_profile(self, user_id: str) -> UserProfileMemory | None:
        ...

    async def write_profile(self, profile: UserProfileMemory) -> UserProfileMemory:
        ...
