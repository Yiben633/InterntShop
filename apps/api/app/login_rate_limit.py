"""Thread-safe, process-local sliding-window limiter for login attempts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import ceil
from threading import Lock
from time import monotonic
from uuid import uuid4


@dataclass(frozen=True, slots=True)
class _Attempt:
    token: str
    started_at: float
    failed: bool


class LoginAttemptLimiter:
    """Reserve concurrent attempts and retain only failed attempts in a time window."""

    def __init__(
        self,
        *,
        limit: int = 5,
        window_seconds: int = 900,
        max_keys: int = 10_000,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if limit < 1 or window_seconds < 1 or max_keys < 1:
            raise ValueError("Login attempt limiter values must be positive.")
        self.limit = limit
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._clock = clock
        self._lock = Lock()
        self._attempts: dict[str, list[_Attempt]] = {}
        self._next_cleanup = 0.0
        self._capacity_retry_at = 0.0

    def reserve(self, key: str) -> tuple[str | None, int | None]:
        """Reserve one slot or return seconds until the oldest slot expires."""
        with self._lock:
            now = self._clock()
            full = key not in self._attempts and len(self._attempts) >= self.max_keys
            if now >= self._next_cleanup or (full and now >= self._capacity_retry_at):
                self._cleanup(now)
            attempts = self._pruned(self._attempts.get(key, []), now)
            if len(attempts) >= self.limit:
                oldest = min(attempt.started_at for attempt in attempts)
                return None, max(1, ceil(oldest + self.window_seconds - now))

            if key not in self._attempts and len(self._attempts) >= self.max_keys:
                # Never discard a live limit or a pending check to admit another key.
                return None, max(1, ceil(self._capacity_retry_at - now))

            token = uuid4().hex
            attempts.append(_Attempt(token, now, False))
            self._attempts[key] = attempts
            self._capacity_retry_at = 0.0
            return token, None

    def record_failure(self, key: str, token: str) -> None:
        """Convert an in-flight reservation into a failed attempt."""
        self._finish(key, token, outcome="failed")

    def record_success(self, key: str, token: str) -> None:
        """Remove this reservation and clear previous failures for the same key."""
        self._finish(key, token, outcome="success")

    def release(self, key: str, token: str) -> None:
        """Remove a reservation when verification failed for a transient reason."""
        self._finish(key, token, outcome="release")

    def _finish(self, key: str, token: str, *, outcome: str) -> None:
        with self._lock:
            now = self._clock()
            attempts = self._pruned(self._attempts.get(key, []), now)
            # A slow request from an expired window cannot change newer attempts.
            if not any(attempt.token == token and not attempt.failed for attempt in attempts):
                return
            self._capacity_retry_at = 0.0
            updated: list[_Attempt] = []
            for attempt in attempts:
                if attempt.token == token:
                    if outcome == "failed":
                        updated.append(_Attempt(token, now, True))
                    continue
                if outcome == "success" and attempt.failed:
                    continue
                updated.append(attempt)
            if updated:
                self._attempts[key] = updated
            else:
                self._attempts.pop(key, None)

    def _cleanup(self, now: float) -> None:
        self._next_cleanup = now + min(60, self.window_seconds)
        for key, attempts in tuple(self._attempts.items()):
            active = self._pruned(attempts, now)
            if active:
                self._attempts[key] = active
            else:
                self._attempts.pop(key, None)
        if len(self._attempts) >= self.max_keys:
            # The first free key is the one whose last slot expires first.
            self._capacity_retry_at = min(
                max(slot.started_at for slot in slots) for slots in self._attempts.values()
            ) + self.window_seconds

    def _pruned(self, attempts: list[_Attempt], now: float) -> list[_Attempt]:
        return [
            attempt
            for attempt in attempts
            if now - attempt.started_at < self.window_seconds
        ]
