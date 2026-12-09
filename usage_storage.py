"""Persistent course-wide model usage accounting.

No student identities, conversation identifiers,
prompts, or responses are stored.
"""

import math
import sqlite3
import uuid

from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class UsageStorage:

    def __init__(self, path):
        self.path = Path(path)

        self.path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.initialize()

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(
            str(self.path),
            timeout=15,
        )

        conn.row_factory = sqlite3.Row

        try:
            yield conn
            conn.commit()

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    def initialize(self):
        with self.connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS usage (
                    request_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    model_name TEXT NOT NULL,
                    request_kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reserved_cost_usd REAL NOT NULL,
                    estimated_cost_usd REAL NOT NULL DEFAULT 0,
                    uncached_tokens INTEGER NOT NULL DEFAULT 0,
                    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
                    cache_write_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS usage_created_at
                ON usage(created_at)
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)

            conn.execute("""
                INSERT OR IGNORE INTO settings (key, value)
                VALUES ('requests_enabled', '1')
            """)

    def requests_enabled(self):
        with self.connection() as conn:
            row = conn.execute("""
                SELECT value FROM settings
                WHERE key = 'requests_enabled'
            """).fetchone()

            return row["value"] == "1"

    def set_requests_enabled(self, enabled):
        with self.connection() as conn:
            conn.execute("""
                INSERT INTO settings (key, value)
                VALUES ('requests_enabled', ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value
            """, ("1" if enabled else "0",))

    def reserve(
        self,
        *,
        budget_usd,
        reserved_cost_usd,
        model_name,
        request_kind,
    ):
        if (
            not math.isfinite(budget_usd)
            or budget_usd <= 0
            or not math.isfinite(reserved_cost_usd)
            or reserved_cost_usd <= 0
        ):
            raise ValueError("Invalid budget or reservation")

        with self.connection() as conn:

            # Prevent concurrent requests from reserving
            # the same remaining budget.
            conn.execute("BEGIN IMMEDIATE")

            enabled = conn.execute("""
                SELECT value FROM settings
                WHERE key = 'requests_enabled'
            """).fetchone()

            if enabled["value"] != "1":
                return None, "Model requests are temporarily suspended."

            totals = conn.execute("""
                SELECT
                    COALESCE(SUM(
                        CASE WHEN status = 'completed'
                        THEN estimated_cost_usd ELSE 0 END
                    ), 0) AS spent,

                    COALESCE(SUM(
                        CASE WHEN status IN ('pending', 'uncertain')
                        THEN reserved_cost_usd ELSE 0 END
                    ), 0) AS reserved

                FROM usage
            """).fetchone()

            committed = totals["spent"] + totals["reserved"]

            if committed + reserved_cost_usd > budget_usd:
                return None, (
                    "The course model usage allowance "
                    "has been reached. Please contact "
                    "the instructor."
                )

            request_id = uuid.uuid4().hex

            conn.execute("""
                INSERT INTO usage (
                    request_id,
                    created_at,
                    model_name,
                    request_kind,
                    status,
                    reserved_cost_usd
                )
                VALUES (?, ?, ?, ?, 'pending', ?)
            """, (
                request_id,
                utc_now(),
                model_name,
                request_kind,
                reserved_cost_usd,
            ))

            return request_id, None

    def complete(
        self,
        *,
        request_id,
        estimated_cost_usd,
        uncached_tokens,
        cache_read_tokens,
        cache_write_tokens,
        output_tokens,
    ):
        if (
            not math.isfinite(estimated_cost_usd)
            or estimated_cost_usd < 0
            or min(
                uncached_tokens,
                cache_read_tokens,
                cache_write_tokens,
                output_tokens,
            ) < 0
        ):
            raise ValueError("Invalid usage accounting")

        with self.connection() as conn:
            result = conn.execute("""
                UPDATE usage
                SET
                    status = 'completed',
                    completed_at = ?,
                    estimated_cost_usd = ?,
                    uncached_tokens = ?,
                    cache_read_tokens = ?,
                    cache_write_tokens = ?,
                    output_tokens = ?
                WHERE request_id = ?
                    AND status IN ('pending', 'uncertain')
            """, (
                utc_now(),
                estimated_cost_usd,
                uncached_tokens,
                cache_read_tokens,
                cache_write_tokens,
                output_tokens,
                request_id,
            ))

            if result.rowcount != 1:
                raise ValueError(
                    "Unknown or already completed reservation"
                )

    def mark_uncertain(self, request_id):
        with self.connection() as conn:
            conn.execute("""
                UPDATE usage
                SET status = 'uncertain',
                    completed_at = ?
                WHERE request_id = ?
                    AND status = 'pending'
            """, (
                utc_now(),
                request_id,
            ))

    def summary(self, since=None):
        query = """
            SELECT
                COUNT(*) AS total_requests,

                COALESCE(SUM(
                    CASE WHEN status = 'completed'
                    THEN 1 ELSE 0 END
                ), 0) AS completed_requests,

                COALESCE(SUM(
                    CASE WHEN status = 'pending'
                    THEN 1 ELSE 0 END
                ), 0) AS pending_requests,

                COALESCE(SUM(
                    CASE WHEN status = 'uncertain'
                    THEN 1 ELSE 0 END
                ), 0) AS uncertain_requests,

                COALESCE(SUM(
                    CASE WHEN status = 'completed'
                    THEN estimated_cost_usd ELSE 0 END
                ), 0) AS spent_usd,

                COALESCE(SUM(
                    CASE WHEN status IN ('pending', 'uncertain')
                    THEN reserved_cost_usd ELSE 0 END
                ), 0) AS reserved_usd,

                COALESCE(SUM(uncached_tokens), 0)
                    AS uncached_tokens,

                COALESCE(SUM(cache_read_tokens), 0)
                    AS cache_read_tokens,

                COALESCE(SUM(cache_write_tokens), 0)
                    AS cache_write_tokens,

                COALESCE(SUM(output_tokens), 0)
                    AS output_tokens

            FROM usage
        """

        parameters = ()

        if since is not None:
            query += " WHERE created_at >= ?"
            parameters = (since.isoformat(),)

        with self.connection() as conn:
            row = conn.execute(
                query,
                parameters,
            ).fetchone()

            return dict(row)

    def daily_summary(self):
        return self.summary(
            datetime.now(timezone.utc)
            - timedelta(hours=24)
        )

    def weekly_summary(self):
        return self.summary(
            datetime.now(timezone.utc)
            - timedelta(days=7)
        )