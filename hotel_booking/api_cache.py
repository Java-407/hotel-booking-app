"""Copies of search answers, kept in Redis for 30 seconds.

Booking and cancelling never read the cache: they always ask PostgreSQL and then raise the
version, so the next search cannot reuse an old answer.
"""
from __future__ import annotations

from typing import Any, Protocol

TTL_SECONDS = 30
VERSION_KEY = "availability:version"


class KeyValueStore(Protocol):
    """What AvailabilityCache needs: read, write with a TTL, and a counter."""

    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str, ttl_seconds: int) -> None: ...
    def increment(self, key: str) -> int: ...


class RedisKeyValueStore:
    """The same three calls on a redis client (decode_responses=True gives str back)."""

    def __init__(self, redis: Any) -> None:
        self._redis = redis

    def get(self, key: str) -> str | None:
        return self._redis.get(key)

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._redis.set(key, value, ex=ttl_seconds)

    def increment(self, key: str) -> int:
        return self._redis.incr(key)


class AvailabilityCache:
    """The search's cache-aside helper. A key carries the version, so a new version starts empty."""

    def __init__(self, store: KeyValueStore) -> None:
        self._store = store

    def key(self, check_in: str, check_out: str) -> str:
        version = self._store.get(VERSION_KEY) or "0"
        return f"availability:v{version}:{check_in}:{check_out}"

    def get(self, key: str) -> str | None:
        return self._store.get(key)

    def set(self, key: str, room_numbers_text: str) -> None:
        self._store.set(key, room_numbers_text, TTL_SECONDS)

    def invalidate(self) -> None:
        self._store.increment(VERSION_KEY)
