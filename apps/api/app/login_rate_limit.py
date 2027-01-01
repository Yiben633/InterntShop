"""Thread-safe, process-local sliding-window limiter for login attempts."""

from __future__ import annotations

from collections import OrderedDict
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
        self._attempts: OrderedDict[str, list[_Attempt]] = OrderedDict()
        self._last_cleanup = 0.0

    def reserve(self, key: str) -> tuple[str | None, int | None]:
        """Reserve one slot or return seconds until the oldest slot expires."""
        now = self._clock()
        with self._lock:
            attempts = self._pruned(self._attempts.get(key, []), now)
            if attempts:
                self._attempts[key] = attempts
                self._attempts.move_to_end(key)
            else:
                self._attempts.pop(key, None)

            if len(attempts) >= self.limit:
                oldest = min(attempt.started_at for attempt in attempts)
                return None, max(1, ceil(oldest + self.window_seconds - now))

            if key not in self._attempts and len(self._attempts) >= self.max_keys:
                self._cleanup(now)
                if len(self._attempts) >= self.max_keys:
                    self._attempts.popitem(last=False)

            token = uuid4().hex
            attempts.append(_Attempt(token, now, False))
            self._attempts[key] = attempts
            self._attempts.move_to_end(key)
            if now - self._last_cleanup >= min(60, self.window_seconds):
                self._cleanup(now)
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
        now = self._clock()
        with self._lock:
            attempts = self._pruned(self._attempts.get(key, []), now)
            found = False
            updated: list[_Attempt] = []
            for attempt in attempts:
                if attempt.token == token:
                    found = True
                    if outcome == "failed":
                        updated.append(_Attempt(token, now, True))
                    continue
                if outcome == "success" and attempt.failed:
                    continue
                updated.append(attempt)
            if not found and outcome == "failed":
                return
            if updated:
                self._attempts[key] = updated
                self._attempts.move_to_end(key)
            else:
                self._attempts.pop(key, None)

    def _cleanup(self, now: float) -> None:
        for key, attempts in tuple(self._attempts.items()):
            active = self._pruned(attempts, now)
            if active:
                self._attempts[key] = active
            else:
                self._attempts.pop(key, None)
        self._last_cleanup = now

    def _pruned(self, attempts: list[_Attempt], now: float) -> list[_Attempt]:
        return [
            attempt
            for attempt in attempts
            if now - attempt.started_at < self.window_seconds
        ]
