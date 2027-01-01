"""Unit tests for the process-local login attempt limiter."""

import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.login_rate_limit import LoginAttemptLimiter


class LoginAttemptLimiterTests(unittest.TestCase):
    def test_failed_attempts_block_until_window_expires(self) -> None:
        now = [100.0]
        limiter = LoginAttemptLimiter(limit=3, window_seconds=60, clock=lambda: now[0])
        for _ in range(3):
            token, retry_after = limiter.reserve("buyer-ip")
            self.assertIsNotNone(token)
            self.assertIsNone(retry_after)
            assert token is not None
            limiter.record_failure("buyer-ip", token)

        token, retry_after = limiter.reserve("buyer-ip")
        self.assertIsNone(token)
        self.assertEqual(retry_after, 60)
        now[0] += 59
        token, retry_after = limiter.reserve("buyer-ip")
        self.assertIsNone(token)
        self.assertEqual(retry_after, 1)
        now[0] += 1
        token, retry_after = limiter.reserve("buyer-ip")
        self.assertIsNotNone(token)
        self.assertIsNone(retry_after)

    def test_success_clears_failures_and_release_does_not_count(self) -> None:
        now = [0.0]
        limiter = LoginAttemptLimiter(limit=2, window_seconds=10, clock=lambda: now[0])
        first, _ = limiter.reserve("same-key")
        second, _ = limiter.reserve("same-key")
        assert first is not None and second is not None
        limiter.record_failure("same-key", first)
        limiter.release("same-key", second)
        reservation, _ = limiter.reserve("same-key")
        assert reservation is not None
        limiter.record_success("same-key", reservation)
        after_success, retry_after = limiter.reserve("same-key")
        self.assertIsNotNone(after_success)
        self.assertIsNone(retry_after)

    def test_concurrent_reservations_cannot_exceed_the_limit(self) -> None:
        limiter = LoginAttemptLimiter(limit=5, window_seconds=60, clock=lambda: 100.0)
        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(lambda _: limiter.reserve("concurrent-key"), range(20)))

        reserved = [token for token, _ in results if token is not None]
        denied = [retry_after for token, retry_after in results if token is None]
        self.assertEqual(len(reserved), 5)
        self.assertEqual(len(denied), 15)
        self.assertTrue(all(retry_after == 60 for retry_after in denied))
        for token in reserved:
            limiter.record_failure("concurrent-key", token)
        self.assertEqual(limiter.reserve("concurrent-key")[1], 60)

    def test_capacity_preserves_live_limits_until_a_key_expires(self) -> None:
        now = [0.0]
        limiter = LoginAttemptLimiter(limit=1, max_keys=2, clock=lambda: now[0])
        failed, _ = limiter.reserve("failed")
        assert failed is not None
        limiter.record_failure("failed", failed)
        now[0] += 10
        pending, _ = limiter.reserve("pending")
        assert pending is not None
        self.assertEqual(limiter.reserve("new"), (None, 890))
        self.assertEqual(limiter.reserve("failed"), (None, 890))
        self.assertIsNone(limiter.reserve("pending")[0])
        now[0] += 890
        self.assertIsNotNone(limiter.reserve("new")[0])
        limiter.release("pending", pending)
        self.assertIsNotNone(limiter.reserve("failed")[0])

    def test_late_success_does_not_clear_a_new_window(self) -> None:
        now = [0.0]
        limiter = LoginAttemptLimiter(limit=1, window_seconds=60, clock=lambda: now[0])
        stale, _ = limiter.reserve("buyer")
        now[0] += 61
        current, _ = limiter.reserve("buyer")
        assert stale is not None and current is not None
        limiter.record_failure("buyer", current)
        limiter.record_success("buyer", stale)
        self.assertEqual(limiter.reserve("buyer"), (None, 60))


if __name__ == "__main__":
    unittest.main()
