import tempfile
import unittest

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from usage_storage import UsageStorage


class TestUsageStorage(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = (
            Path(self.temp_dir.name) / "usage.sqlite3"
        )
        self.storage = UsageStorage(self.path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def reserve(self, cost=0.10, budget=1.00):
        return self.storage.reserve(
            budget_usd=budget,
            reserved_cost_usd=cost,
            model_name="test-model",
            request_kind="test",
        )

    def complete(self, request_id, cost=0.02):
        self.storage.complete(
            request_id=request_id,
            estimated_cost_usd=cost,
            uncached_tokens=100,
            cache_read_tokens=500,
            cache_write_tokens=50,
            output_tokens=200,
        )

    def test_initial_state(self):
        summary = self.storage.summary()

        self.assertEqual(summary["total_requests"], 0)
        self.assertEqual(summary["spent_usd"], 0)
        self.assertEqual(summary["reserved_usd"], 0)
        self.assertTrue(self.storage.requests_enabled())

    def test_reservation(self):
        request_id, error = self.reserve()

        self.assertIsNotNone(request_id)
        self.assertIsNone(error)

        summary = self.storage.summary()

        self.assertEqual(summary["pending_requests"], 1)
        self.assertAlmostEqual(
            summary["reserved_usd"], 0.10
        )

    def test_completion(self):
        request_id, _ = self.reserve()
        self.complete(request_id)

        summary = self.storage.summary()

        self.assertEqual(summary["completed_requests"], 1)
        self.assertEqual(summary["pending_requests"], 0)
        self.assertAlmostEqual(summary["spent_usd"], 0.02)
        self.assertEqual(summary["reserved_usd"], 0)
        self.assertEqual(summary["cache_read_tokens"], 500)
        self.assertEqual(summary["cache_write_tokens"], 50)
        self.assertEqual(summary["uncached_tokens"], 100)
        self.assertEqual(summary["output_tokens"], 200)

    def test_budget_exhaustion(self):
        request_id, _ = self.reserve(cost=0.80)
        self.assertIsNotNone(request_id)

        request_id, error = self.reserve(cost=0.30)

        self.assertIsNone(request_id)
        self.assertIsNotNone(error)

    def test_released_reservation(self):
        request_id, _ = self.reserve(cost=0.90)
        self.complete(request_id, cost=0.10)

        request_id, error = self.reserve(cost=0.80)

        self.assertIsNotNone(request_id)
        self.assertIsNone(error)

    def test_suspension(self):
        self.storage.set_requests_enabled(False)

        request_id, error = self.reserve()

        self.assertIsNone(request_id)
        self.assertIsNotNone(error)

        self.storage.set_requests_enabled(True)

        request_id, error = self.reserve()

        self.assertIsNotNone(request_id)
        self.assertIsNone(error)

    def test_uncertain_request(self):
        request_id, _ = self.reserve(cost=0.80)

        self.storage.mark_uncertain(request_id)

        summary = self.storage.summary()

        self.assertEqual(summary["uncertain_requests"], 1)
        self.assertEqual(summary["pending_requests"], 0)
        self.assertAlmostEqual(
            summary["reserved_usd"], 0.80
        )

        request_id, _ = self.reserve(cost=0.30)

        self.assertIsNone(request_id)

    def test_persistence(self):
        request_id, _ = self.reserve()
        self.complete(request_id)

        self.reserve(cost=0.30)
        self.storage.set_requests_enabled(False)

        reopened = UsageStorage(self.path)
        summary = reopened.summary()

        self.assertAlmostEqual(summary["spent_usd"], 0.02)
        self.assertAlmostEqual(
            summary["reserved_usd"], 0.30
        )
        self.assertFalse(reopened.requests_enabled())

    def test_concurrent_reservations(self):
        def attempt(_):
            request_id, _ = self.reserve(
                cost=0.25,
                budget=1.00,
            )
            return request_id is not None

        with ThreadPoolExecutor(max_workers=10) as pool:
            results = list(pool.map(attempt, range(20)))

        self.assertEqual(sum(results), 4)

        summary = self.storage.summary()

        self.assertEqual(summary["pending_requests"], 4)
        self.assertAlmostEqual(
            summary["reserved_usd"], 1.00
        )

    def test_duplicate_completion(self):
        request_id, _ = self.reserve()
        self.complete(request_id)

        with self.assertRaises(ValueError):
            self.complete(request_id)

        summary = self.storage.summary()

        self.assertAlmostEqual(summary["spent_usd"], 0.02)

    def test_invalid_reservation(self):
        for cost in [-1, 0, float("nan"), float("inf")]:
            with self.assertRaises(ValueError):
                self.reserve(cost=cost)

    def test_time_filtered_summaries(self):
        request_id, _ = self.reserve()
        self.complete(request_id)

        for summary in [
            self.storage.daily_summary(),
            self.storage.weekly_summary(),
        ]:
            self.assertEqual(summary["completed_requests"], 1)
            self.assertAlmostEqual(summary["spent_usd"], 0.02)


if __name__ == "__main__":
    unittest.main(verbosity=2)