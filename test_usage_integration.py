
import ast
import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock

from usage_storage import UsageStorage


class UsageIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.db_path = Path(self.temp_dir.name) / "usage.sqlite3"
        self.usage = UsageStorage(self.db_path)

        self.client = Mock()
        self.session_storage = Mock()

        self.client.converse.return_value = {
            "usage": {
                "inputTokens": 1000,
                "cacheReadInputTokens": 500,
                "cacheWriteInputTokens": 200,
                "outputTokens": 100,
            },
            "output": {
                "message": {
                    "content": [{"text": "Test answer"}]
                }
            },
        }

        self.env = {
            "json": json,
            "uuid": __import__("uuid"),
            "PROVIDER": "bedrock",
            "MODEL": "test-model",
            "APP_NAME": "Anna",
            "COURSE_BUDGET_USD": 300.0,
            "INPUT_USD_PER_M": 2.20,
            "CACHED_INPUT_USD_PER_M": 0.22,
            "CACHE_WRITE_USD_PER_M": 2.75,
            "OUTPUT_USD_PER_M": 11.00,
            "MAX_OUTPUT_TOKENS": 1000,
            "usage_storage": self.usage,
            "storage": self.session_storage,
            "client": self.client,
            "st": Mock(),
            "now": lambda: "2026-12-09T12:00:00+00:00",
            "check_usage_limits": lambda cid: (True, None),
        }

        self.env["st"].session_state.student_id = "test-student"

        source = Path(__file__).with_name("app.py")
        tree = ast.parse(source.read_text(encoding="utf-8"))

        names = {
            "estimate_reservation_cost",
            "record_usage",
            "call_tutor",
        }

        functions = [
            node for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name in names
        ]

        self.assertEqual(len(functions), len(names))

        module = ast.Module(body=functions, type_ignores=[])

        exec(
            compile(module, str(source), "exec"),
            self.env,
        )

    def call(self):
        return self.env["call_tutor"](
            cid="test-conversation",
            instructions="You are a mathematics tutor.",
            input_value="What is a topological space?",
            request_kind="test",
        )

    def test_successful_inference(self):
        answer, error = self.call()

        self.assertEqual(answer, "Test answer")
        self.assertIsNone(error)

        summary = self.usage.summary()

        self.assertEqual(summary["completed_requests"], 1)
        self.assertEqual(summary["reserved_usd"], 0)
        self.assertAlmostEqual(summary["spent_usd"], 0.00396)

        self.client.converse.assert_called_once()

    def test_insufficient_budget(self):
        self.env["COURSE_BUDGET_USD"] = 0.001

        answer, error = self.call()

        self.assertIsNone(answer)
        self.assertIsNotNone(error)
        self.client.converse.assert_not_called()

    def test_provider_failure(self):
        self.client.converse.side_effect = RuntimeError(
            "Simulated provider failure"
        )

        answer, error = self.call()

        self.assertIsNone(answer)
        self.assertIsNotNone(error)

        summary = self.usage.summary()

        self.assertEqual(summary["uncertain_requests"], 1)
        self.assertGreater(summary["reserved_usd"], 0)

    def test_missing_usage(self):
        del self.client.converse.return_value["usage"]

        answer, error = self.call()

        self.assertIsNone(answer)
        self.assertIsNotNone(error)

        summary = self.usage.summary()

        self.assertEqual(summary["uncertain_requests"], 1)
        self.assertGreater(summary["reserved_usd"], 0)

    def test_manual_suspension(self):
        self.usage.set_requests_enabled(False)

        answer, error = self.call()

        self.assertIsNone(answer)
        self.assertIsNotNone(error)
        self.client.converse.assert_not_called()

    def test_database_failure(self):
        self.usage.reserve = Mock(
            side_effect=RuntimeError("Database unavailable")
        )

        answer, error = self.call()

        self.assertIsNone(answer)
        self.assertIsNotNone(error)
        self.client.converse.assert_not_called()

    def test_persistence_after_restart(self):
        answer, error = self.call()
        self.assertIsNone(error)

        reopened = UsageStorage(self.db_path)
        self.env["usage_storage"] = reopened

        self.assertAlmostEqual(
            reopened.summary()["spent_usd"],
            0.00396,
        )

        estimate = self.env["estimate_reservation_cost"](
            "You are a mathematics tutor.",
            "What is a topological space?",
        )

        self.env["COURSE_BUDGET_USD"] = estimate + 0.001

        self.client.converse.reset_mock()

        answer, error = self.call()

        self.assertIsNone(answer)
        self.assertIsNotNone(error)
        self.client.converse.assert_not_called()


if __name__ == "__main__":
    unittest.main()
