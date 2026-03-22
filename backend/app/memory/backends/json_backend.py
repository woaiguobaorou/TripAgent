from __future__ import annotations

import asyncio
import json
from pathlib import Path

from app.models.internal import UserProfileMemory


class JsonMemoryBackend:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()

    async def load_profile(self, user_id: str) -> UserProfileMemory | None:
        data = await self._read_all()
        profile = data.get(user_id)
        if profile is None:
            return None
        return UserProfileMemory.model_validate(profile)

    async def write_profile(self, profile: UserProfileMemory) -> UserProfileMemory:
        async with self._lock:
            data = await self._read_all()
            data[profile.user_id] = profile.model_dump(mode="json")
            await asyncio.to_thread(self._write_all_sync, data)
        return profile

    async def _read_all(self) -> dict[str, dict]:
        if not self._path.exists():
            return {}
        return await asyncio.to_thread(self._read_all_sync)

    def _read_all_sync(self) -> dict[str, dict]:
        with self._path.open("r", encoding="utf-8") as file:
            return json.load(file)

    def _write_all_sync(self, data: dict[str, dict]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
