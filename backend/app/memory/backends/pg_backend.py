from __future__ import annotations

from app.core.exceptions import ConfigurationError


class PostgresMemoryBackend:
    async def load_profile(self, user_id: str):  # pragma: no cover - Phase 2 placeholder
        raise ConfigurationError("Postgres memory backend is reserved for Phase 2.")

    async def write_profile(self, profile):  # pragma: no cover - Phase 2 placeholder
        raise ConfigurationError("Postgres memory backend is reserved for Phase 2.")
