from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, Optional, Sequence


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ExperimentStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self._create_schema()

    def close(self) -> None:
        self.connection.close()

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS experiments (
                experiment_id TEXT PRIMARY KEY,
                config_json TEXT NOT NULL,
                created_utc TEXT NOT NULL,
                updated_utc TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jobs (
                job_key TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                case_id TEXT NOT NULL,
                transform TEXT NOT NULL,
                variant_idx INTEGER NOT NULL,
                repeat_idx INTEGER NOT NULL,
                prompt_hash TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                retry_count INTEGER NOT NULL DEFAULT 0,
                stale_reset_count INTEGER NOT NULL DEFAULT 0,
                next_attempt_epoch REAL,
                raw_response TEXT,
                parse_meta_json TEXT,
                evaluation_json TEXT,
                api_meta_json TEXT,
                latency_s REAL,
                error_category TEXT,
                error_message TEXT,
                http_status INTEGER,
                created_utc TEXT NOT NULL,
                updated_utc TEXT NOT NULL,
                FOREIGN KEY(experiment_id) REFERENCES experiments(experiment_id)
            );

            CREATE TABLE IF NOT EXISTS attempt_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                experiment_id TEXT NOT NULL,
                job_key TEXT NOT NULL,
                attempt_no INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                category TEXT,
                message TEXT,
                http_status INTEGER,
                delay_seconds REAL,
                latency_s REAL,
                event_utc TEXT NOT NULL,
                FOREIGN KEY(experiment_id) REFERENCES experiments(experiment_id),
                FOREIGN KEY(job_key) REFERENCES jobs(job_key)
            );

            CREATE INDEX IF NOT EXISTS idx_jobs_status_next
                ON jobs(experiment_id, status, next_attempt_epoch);
            CREATE INDEX IF NOT EXISTS idx_jobs_model_case
                ON jobs(experiment_id, model, case_id);
            CREATE INDEX IF NOT EXISTS idx_attempt_events_job
                ON attempt_events(experiment_id, job_key, event_id);
            """
        )
        # Safe migration from alpha1 databases.
        existing = {
            row[1] for row in self.connection.execute("PRAGMA table_info(jobs)").fetchall()
        }
        if "retry_count" not in existing:
            self.connection.execute(
                "ALTER TABLE jobs ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0"
            )
        if "stale_reset_count" not in existing:
            self.connection.execute(
                "ALTER TABLE jobs ADD COLUMN stale_reset_count INTEGER NOT NULL DEFAULT 0"
            )
        self.connection.commit()

    def _event(
        self,
        *,
        experiment_id: str,
        job_key: str,
        attempt_no: int,
        event_type: str,
        category: Optional[str] = None,
        message: Optional[str] = None,
        http_status: Optional[int] = None,
        delay_seconds: Optional[float] = None,
        latency_s: Optional[float] = None,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO attempt_events(
                experiment_id, job_key, attempt_no, event_type, category,
                message, http_status, delay_seconds, latency_s, event_utc
            ) VALUES(?,?,?,?,?,?,?,?,?,?)
            """,
            (
                experiment_id,
                job_key,
                int(attempt_no),
                event_type,
                category,
                (message[:4000] if message else None),
                http_status,
                delay_seconds,
                latency_s,
                utc_now(),
            ),
        )

    def register_experiment(self, experiment_id: str, config: Dict[str, Any]) -> None:
        now = utc_now()
        config_json = json.dumps(config, ensure_ascii=False, sort_keys=True)
        existing = self.connection.execute(
            "SELECT config_json FROM experiments WHERE experiment_id=?", (experiment_id,)
        ).fetchone()
        if existing is not None and existing["config_json"] != config_json:
            raise ValueError(
                f"Experiment ID {experiment_id!r} already exists with a different configuration"
            )
        self.connection.execute(
            """
            INSERT INTO experiments(experiment_id, config_json, created_utc, updated_utc)
            VALUES(?,?,?,?)
            ON CONFLICT(experiment_id) DO UPDATE SET updated_utc=excluded.updated_utc
            """,
            (experiment_id, config_json, now, now),
        )
        self.connection.commit()

    def add_jobs(self, jobs: Iterable[Dict[str, Any]]) -> int:
        now = utc_now()
        inserted = 0
        with self.connection:
            for job in jobs:
                cursor = self.connection.execute(
                    """
                    INSERT OR IGNORE INTO jobs(
                        job_key, experiment_id, provider, model, case_id, transform,
                        variant_idx, repeat_idx, prompt_hash, payload_json, status,
                        attempts, retry_count, stale_reset_count, created_utc, updated_utc
                    ) VALUES(?,?,?,?,?,?,?,?,?,?, 'pending', 0, 0, 0, ?, ?)
                    """,
                    (
                        job["job_key"], job["experiment_id"], job["provider"],
                        job["model"], job["case_id"], job["transform"],
                        int(job["variant_idx"]), int(job["repeat_idx"]),
                        job["prompt_hash"],
                        json.dumps(job["payload"], ensure_ascii=False, sort_keys=True),
                        now, now,
                    ),
                )
                inserted += cursor.rowcount
        return inserted

    def reset_stale_running(self, experiment_id: str) -> int:
        rows = self.connection.execute(
            "SELECT job_key, attempts FROM jobs WHERE experiment_id=? AND status='running'",
            (experiment_id,),
        ).fetchall()
        if not rows:
            return 0
        with self.connection:
            for row in rows:
                self.connection.execute(
                    """
                    UPDATE jobs SET status='pending', stale_reset_count=stale_reset_count+1,
                        updated_utc=? WHERE job_key=?
                    """,
                    (utc_now(), row["job_key"]),
                )
                self._event(
                    experiment_id=experiment_id,
                    job_key=row["job_key"],
                    attempt_no=int(row["attempts"]),
                    event_type="stale_running_reset",
                    category="process_interruption",
                    message="A job left in running state was reset to pending on resume.",
                )
        return len(rows)

    def requeue_failed(
        self,
        experiment_id: str,
        categories: Optional[Sequence[str]] = None,
    ) -> int:
        params: list[Any] = [experiment_id]
        clause = ""
        if categories:
            placeholders = ",".join("?" for _ in categories)
            clause = f" AND error_category IN ({placeholders})"
            params.extend(categories)
        rows = self.connection.execute(
            f"""
            SELECT job_key, attempts, error_category FROM jobs
            WHERE experiment_id=? AND status='failed_terminal'{clause}
            """,
            tuple(params),
        ).fetchall()
        if not rows:
            return 0
        with self.connection:
            for row in rows:
                self.connection.execute(
                    """
                    UPDATE jobs SET status='pending', next_attempt_epoch=NULL,
                        error_category=NULL, error_message=NULL, http_status=NULL,
                        updated_utc=? WHERE job_key=?
                    """,
                    (utc_now(), row["job_key"]),
                )
                self._event(
                    experiment_id=experiment_id,
                    job_key=row["job_key"],
                    attempt_no=int(row["attempts"]),
                    event_type="terminal_requeued",
                    category=row["error_category"],
                    message="Terminal job manually requeued after the underlying issue was fixed.",
                )
        return len(rows)

    def next_ready_job(self, experiment_id: str, now_epoch: float) -> Optional[Dict[str, Any]]:
        row = self.connection.execute(
            """
            SELECT * FROM jobs
            WHERE experiment_id=?
              AND (status='pending' OR (status='retry_wait' AND COALESCE(next_attempt_epoch,0)<=?))
            ORDER BY model, case_id, transform, variant_idx, repeat_idx
            LIMIT 1
            """,
            (experiment_id, now_epoch),
        ).fetchone()
        if row is None:
            return None
        attempt_no = int(row["attempts"]) + 1
        with self.connection:
            self.connection.execute(
                "UPDATE jobs SET status='running', attempts=attempts+1, updated_utc=? WHERE job_key=?",
                (utc_now(), row["job_key"]),
            )
            self._event(
                experiment_id=experiment_id,
                job_key=row["job_key"],
                attempt_no=attempt_no,
                event_type="attempt_started",
            )
        result = dict(row)
        result["attempts"] = attempt_no
        result["payload"] = json.loads(row["payload_json"])
        return result

    def _job_identity(self, job_key: str) -> tuple[str, int]:
        row = self.connection.execute(
            "SELECT experiment_id, attempts FROM jobs WHERE job_key=?", (job_key,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown job key: {job_key}")
        return str(row["experiment_id"]), int(row["attempts"])

    def mark_success(
        self,
        job_key: str,
        raw_response: str,
        parse_meta: Dict[str, Any],
        evaluation: Dict[str, Any],
        api_meta: Dict[str, Any],
        latency_s: float,
    ) -> None:
        experiment_id, attempt_no = self._job_identity(job_key)
        with self.connection:
            self.connection.execute(
                """
                UPDATE jobs SET
                    status='succeeded', next_attempt_epoch=NULL, raw_response=?,
                    parse_meta_json=?, evaluation_json=?, api_meta_json=?, latency_s=?,
                    error_category=NULL, error_message=NULL, http_status=NULL, updated_utc=?
                WHERE job_key=?
                """,
                (
                    raw_response,
                    json.dumps(parse_meta, ensure_ascii=False, sort_keys=True),
                    json.dumps(evaluation, ensure_ascii=False, sort_keys=True),
                    json.dumps(api_meta, ensure_ascii=False, sort_keys=True),
                    float(latency_s), utc_now(), job_key,
                ),
            )
            self._event(
                experiment_id=experiment_id,
                job_key=job_key,
                attempt_no=attempt_no,
                event_type="succeeded",
                latency_s=float(latency_s),
            )

    def mark_retry(
        self,
        job_key: str,
        next_attempt_epoch: float,
        category: str,
        message: str,
        http_status: Optional[int],
        delay_seconds: Optional[float] = None,
        latency_s: Optional[float] = None,
    ) -> None:
        experiment_id, attempt_no = self._job_identity(job_key)
        with self.connection:
            self.connection.execute(
                """
                UPDATE jobs SET status='retry_wait', next_attempt_epoch=?,
                    retry_count=retry_count+1, error_category=?, error_message=?,
                    http_status=?, updated_utc=? WHERE job_key=?
                """,
                (
                    next_attempt_epoch, category, message[:4000], http_status,
                    utc_now(), job_key,
                ),
            )
            self._event(
                experiment_id=experiment_id,
                job_key=job_key,
                attempt_no=attempt_no,
                event_type="retry_scheduled",
                category=category,
                message=message,
                http_status=http_status,
                delay_seconds=delay_seconds,
                latency_s=latency_s,
            )

    def mark_terminal(
        self,
        job_key: str,
        category: str,
        message: str,
        http_status: Optional[int],
        latency_s: Optional[float] = None,
    ) -> None:
        experiment_id, attempt_no = self._job_identity(job_key)
        with self.connection:
            self.connection.execute(
                """
                UPDATE jobs SET status='failed_terminal', next_attempt_epoch=NULL,
                    error_category=?, error_message=?, http_status=?, updated_utc=?
                WHERE job_key=?
                """,
                (category, message[:4000], http_status, utc_now(), job_key),
            )
            self._event(
                experiment_id=experiment_id,
                job_key=job_key,
                attempt_no=attempt_no,
                event_type="failed_terminal",
                category=category,
                message=message,
                http_status=http_status,
                latency_s=latency_s,
            )

    def status_counts(self, experiment_id: str) -> Dict[str, int]:
        rows = self.connection.execute(
            "SELECT status, COUNT(*) AS n FROM jobs WHERE experiment_id=? GROUP BY status",
            (experiment_id,),
        ).fetchall()
        return {row["status"]: int(row["n"]) for row in rows}

    def earliest_retry_epoch(self, experiment_id: str) -> Optional[float]:
        row = self.connection.execute(
            "SELECT MIN(next_attempt_epoch) AS value FROM jobs WHERE experiment_id=? AND status='retry_wait'",
            (experiment_id,),
        ).fetchone()
        return float(row["value"]) if row and row["value"] is not None else None

    def total_cost_usd(
        self,
        experiment_id: str,
        input_cost_per_million: float,
        output_cost_per_million: float,
    ) -> float:
        rows = self.connection.execute(
            "SELECT api_meta_json FROM jobs WHERE experiment_id=? AND status='succeeded'",
            (experiment_id,),
        ).fetchall()
        total = 0.0
        for row in rows:
            meta = json.loads(row["api_meta_json"] or "{}")
            usage = meta.get("usage") or {}
            prompt = usage.get("prompt_tokens") or 0
            completion = usage.get("completion_tokens") or 0
            total += float(prompt) * input_cost_per_million / 1_000_000
            total += float(completion) * output_cost_per_million / 1_000_000
        return total

    def integrity_check(self) -> str:
        row = self.connection.execute("PRAGMA integrity_check").fetchone()
        return str(row[0]) if row else "unknown"

    def iter_export_rows(self, experiment_id: str) -> Iterator[Dict[str, Any]]:
        event_rows = self.connection.execute(
            """
            SELECT * FROM attempt_events WHERE experiment_id=?
            ORDER BY job_key, event_id
            """,
            (experiment_id,),
        ).fetchall()
        events_by_job: Dict[str, list[Dict[str, Any]]] = {}
        for event in event_rows:
            item = dict(event)
            item.pop("experiment_id", None)
            item.pop("job_key", None)
            events_by_job.setdefault(str(event["job_key"]), []).append(item)

        rows = self.connection.execute(
            "SELECT * FROM jobs WHERE experiment_id=? ORDER BY model, case_id, transform, variant_idx, repeat_idx",
            (experiment_id,),
        )
        for row in rows:
            item = dict(row)
            payload = json.loads(item.pop("payload_json"))
            item["payload"] = payload
            for source, target in (
                ("parse_meta_json", "parse_meta"),
                ("evaluation_json", "evaluation"),
                ("api_meta_json", "api_meta"),
            ):
                raw = item.pop(source)
                item[target] = json.loads(raw) if raw else None
            item["attempt_history"] = events_by_job.get(item["job_key"], [])
            yield item
