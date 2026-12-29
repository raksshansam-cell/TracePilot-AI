"""SQLite persistence layer for TracePilot AI."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from backend.pricing import DEFAULT_PRICING_ENTRIES, ModelPricing


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


class Storage:
    """Thread-safe SQLite store for traces, durable telemetry queue, prompts, evals, and alerts."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()
        self._seed_defaults()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=15.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS traces (
                    trace_id TEXT PRIMARY KEY,
                    langfuse_trace_id TEXT,
                    name TEXT NOT NULL,
                    workflow TEXT,
                    session_id TEXT,
                    user_id TEXT,
                    requested_provider TEXT,
                    requested_model TEXT,
                    provider TEXT,
                    model TEXT,
                    status TEXT NOT NULL,
                    is_fault_injection INTEGER NOT NULL DEFAULT 0,
                    start_time TEXT NOT NULL,
                    end_time TEXT,
                    duration_ms REAL,
                    llm_latency_ms REAL,
                    input_tokens INTEGER,
                    output_tokens INTEGER,
                    total_tokens INTEGER,
                    reasoning_tokens INTEGER,
                    cached_tokens INTEGER,
                    estimated_cost_usd REAL,
                    prompt_name TEXT,
                    prompt_version INTEGER,
                    error_category TEXT,
                    error_message TEXT,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    fallback_used INTEGER NOT NULL DEFAULT 0,
                    delivery_status TEXT NOT NULL DEFAULT 'pending',
                    metadata_json TEXT,
                    input_json TEXT,
                    output_json TEXT,
                    langfuse_url TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_traces_created_at ON traces(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_traces_workflow ON traces(workflow);
                CREATE INDEX IF NOT EXISTS idx_traces_provider ON traces(provider);
                CREATE INDEX IF NOT EXISTS idx_traces_session ON traces(session_id);

                CREATE TABLE IF NOT EXISTS observations (
                    observation_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL,
                    parent_observation_id TEXT,
                    name TEXT NOT NULL,
                    obs_type TEXT NOT NULL,
                    provider TEXT,
                    model TEXT,
                    status TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT,
                    duration_ms REAL,
                    input_tokens INTEGER,
                    output_tokens INTEGER,
                    total_tokens INTEGER,
                    reasoning_tokens INTEGER,
                    cached_tokens INTEGER,
                    level TEXT NOT NULL DEFAULT 'DEFAULT',
                    status_message TEXT,
                    input_json TEXT,
                    output_json TEXT,
                    metadata_json TEXT,
                    FOREIGN KEY (trace_id) REFERENCES traces(trace_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_obs_trace_id ON observations(trace_id);

                CREATE TABLE IF NOT EXISTS telemetry_queue (
                    id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_retry_at TEXT,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_tqueue_status ON telemetry_queue(status, next_retry_at);

                CREATE TABLE IF NOT EXISTS pricing_registry (
                    model_id TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    input_price_per_1m REAL NOT NULL,
                    output_price_per_1m REAL NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    pricing_date TEXT NOT NULL,
                    pricing_source TEXT NOT NULL,
                    pricing_verified INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS prompts (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    prompt_text TEXT NOT NULL,
                    config_json TEXT,
                    labels_json TEXT,
                    commit_message TEXT,
                    sync_status TEXT NOT NULL DEFAULT 'local_only',
                    langfuse_version INTEGER,
                    created_at TEXT NOT NULL,
                    UNIQUE(name, version)
                );

                CREATE TABLE IF NOT EXISTS eval_runs (
                    run_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    dataset_name TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    prompt_name TEXT,
                    prompt_version INTEGER,
                    total_tasks INTEGER NOT NULL,
                    completed_tasks INTEGER NOT NULL DEFAULT 0,
                    success_rate REAL,
                    avg_latency_ms REAL,
                    total_tokens INTEGER,
                    estimated_cost_usd REAL,
                    metrics_json TEXT,
                    status TEXT NOT NULL DEFAULT 'running',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS eval_results (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    trace_id TEXT,
                    passed INTEGER NOT NULL,
                    deterministic_scores_json TEXT NOT NULL,
                    judge_scores_json TEXT,
                    latency_ms REAL,
                    input_tokens INTEGER,
                    output_tokens INTEGER,
                    estimated_cost_usd REAL,
                    output_text TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES eval_runs(run_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS alert_rules (
                    rule_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    threshold REAL NOT NULL,
                    comparison TEXT NOT NULL DEFAULT 'gt',
                    severity TEXT NOT NULL DEFAULT 'warning',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    window_minutes INTEGER NOT NULL DEFAULT 60,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alerts (
                    alert_id TEXT PRIMARY KEY,
                    rule_id TEXT NOT NULL,
                    rule_name TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    triggering_value REAL NOT NULL,
                    threshold REAL NOT NULL,
                    message TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    acknowledged_at TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            # Safe schema migrations for existing SQLite databases
            trace_cols = {r["name"] for r in conn.execute("PRAGMA table_info(traces)").fetchall()}
            if "requested_provider" not in trace_cols:
                conn.execute("ALTER TABLE traces ADD COLUMN requested_provider TEXT")
                conn.execute(
                    "UPDATE traces SET requested_provider = provider WHERE requested_provider IS NULL"
                )
            if "requested_model" not in trace_cols:
                conn.execute("ALTER TABLE traces ADD COLUMN requested_model TEXT")
                conn.execute(
                    "UPDATE traces SET requested_model = model WHERE requested_model IS NULL"
                )
            if "is_fault_injection" not in trace_cols:
                conn.execute(
                    "ALTER TABLE traces ADD COLUMN is_fault_injection INTEGER NOT NULL DEFAULT 0"
                )
                conn.execute(
                    "UPDATE traces SET is_fault_injection = 1 WHERE error_category = 'FaultInjectionError'"
                )

            pricing_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(pricing_registry)").fetchall()
            }
            if "pricing_verified" not in pricing_cols:
                conn.execute(
                    "ALTER TABLE pricing_registry ADD COLUMN pricing_verified INTEGER NOT NULL DEFAULT 0"
                )

    def _seed_defaults(self) -> None:
        now = utcnow_iso()
        with self._conn() as conn:
            for entry in DEFAULT_PRICING_ENTRIES:
                conn.execute(
                    """
                    INSERT INTO pricing_registry
                    (model_id, provider, input_price_per_1m, output_price_per_1m,
                     currency, pricing_date, pricing_source, pricing_verified, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(model_id) DO UPDATE SET
                        input_price_per_1m=excluded.input_price_per_1m,
                        output_price_per_1m=excluded.output_price_per_1m,
                        pricing_date=excluded.pricing_date,
                        pricing_source=excluded.pricing_source,
                        pricing_verified=excluded.pricing_verified,
                        updated_at=excluded.updated_at
                    WHERE pricing_registry.pricing_verified = 0
                    """,
                    (
                        entry.model_id,
                        entry.provider,
                        entry.input_price_per_1m,
                        entry.output_price_per_1m,
                        entry.currency,
                        entry.pricing_date,
                        entry.pricing_source,
                        1 if entry.pricing_verified else 0,
                        now,
                    ),
                )

            default_rules = [
                ("rule-error-rate", "High Error Rate", "error_rate", 0.20, "gt", "critical", 60),
                (
                    "rule-latency-p95",
                    "High P95 Latency (ms)",
                    "p95_latency_ms",
                    8000.0,
                    "gt",
                    "warning",
                    60,
                ),
                (
                    "rule-retry-rate",
                    "Excessive Retry Rate",
                    "retry_rate",
                    0.30,
                    "gt",
                    "warning",
                    60,
                ),
                (
                    "rule-token-limit",
                    "Hourly Token Budget",
                    "total_tokens",
                    500000.0,
                    "gt",
                    "warning",
                    60,
                ),
                (
                    "rule-cost-budget",
                    "Hourly Cost Budget (USD)",
                    "estimated_cost_usd",
                    5.0,
                    "gt",
                    "critical",
                    60,
                ),
                (
                    "rule-telemetry-outage",
                    "Telemetry Delivery Failures",
                    "failed_deliveries",
                    3.0,
                    "gt",
                    "critical",
                    60,
                ),
            ]
            for rule_id, name, metric, threshold, comp, sev, win in default_rules:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO alert_rules
                    (rule_id, name, metric, threshold, comparison, severity, enabled, window_minutes, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (rule_id, name, metric, threshold, comp, sev, win, now),
                )

    # --- Settings ---
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                return default
            return json.loads(row["value_json"])

    def set_setting(self, key: str, value: Any) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                """,
                (key, json.dumps(value), utcnow_iso()),
            )

    # --- Pricing ---
    def list_pricing(self) -> list[ModelPricing]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM pricing_registry ORDER BY provider, model_id"
            ).fetchall()
            return [
                ModelPricing(
                    model_id=r["model_id"],
                    provider=r["provider"],
                    input_price_per_1m=r["input_price_per_1m"],
                    output_price_per_1m=r["output_price_per_1m"],
                    currency=r["currency"],
                    pricing_date=r["pricing_date"],
                    pricing_source=r["pricing_source"],
                    pricing_verified=bool(r["pricing_verified"]),
                )
                for r in rows
            ]

    def get_pricing(self, model_id: str) -> ModelPricing | None:
        with self._conn() as conn:
            r = conn.execute(
                "SELECT * FROM pricing_registry WHERE model_id = ?", (model_id,)
            ).fetchone()
            if r is None:
                return None
            return ModelPricing(
                model_id=r["model_id"],
                provider=r["provider"],
                input_price_per_1m=r["input_price_per_1m"],
                output_price_per_1m=r["output_price_per_1m"],
                currency=r["currency"],
                pricing_date=r["pricing_date"],
                pricing_source=r["pricing_source"],
                pricing_verified=bool(r["pricing_verified"]),
            )

    def upsert_pricing(self, entry: ModelPricing) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO pricing_registry
                (model_id, provider, input_price_per_1m, output_price_per_1m,
                 currency, pricing_date, pricing_source, pricing_verified, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(model_id) DO UPDATE SET
                    provider=excluded.provider,
                    input_price_per_1m=excluded.input_price_per_1m,
                    output_price_per_1m=excluded.output_price_per_1m,
                    currency=excluded.currency,
                    pricing_date=excluded.pricing_date,
                    pricing_source=excluded.pricing_source,
                    pricing_verified=excluded.pricing_verified,
                    updated_at=excluded.updated_at
                """,
                (
                    entry.model_id,
                    entry.provider,
                    entry.input_price_per_1m,
                    entry.output_price_per_1m,
                    entry.currency,
                    entry.pricing_date,
                    entry.pricing_source,
                    1 if entry.pricing_verified else 0,
                    utcnow_iso(),
                ),
            )

    # --- Traces & Observations ---
    def save_trace(self, trace: dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO traces (
                    trace_id, langfuse_trace_id, name, workflow, session_id, user_id,
                    requested_provider, requested_model, provider, model, status, is_fault_injection,
                    start_time, end_time, duration_ms, llm_latency_ms,
                    input_tokens, output_tokens, total_tokens, reasoning_tokens, cached_tokens,
                    estimated_cost_usd, prompt_name, prompt_version, error_category, error_message,
                    retry_count, fallback_used, delivery_status, metadata_json, input_json,
                    output_json, langfuse_url, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trace_id) DO UPDATE SET
                    langfuse_trace_id=excluded.langfuse_trace_id,
                    requested_provider=COALESCE(excluded.requested_provider, traces.requested_provider),
                    requested_model=COALESCE(excluded.requested_model, traces.requested_model),
                    provider=excluded.provider,
                    model=excluded.model,
                    status=excluded.status,
                    is_fault_injection=MAX(traces.is_fault_injection, excluded.is_fault_injection),
                    end_time=excluded.end_time,
                    duration_ms=excluded.duration_ms,
                    llm_latency_ms=excluded.llm_latency_ms,
                    input_tokens=excluded.input_tokens,
                    output_tokens=excluded.output_tokens,
                    total_tokens=excluded.total_tokens,
                    reasoning_tokens=excluded.reasoning_tokens,
                    cached_tokens=excluded.cached_tokens,
                    estimated_cost_usd=excluded.estimated_cost_usd,
                    prompt_name=excluded.prompt_name,
                    prompt_version=excluded.prompt_version,
                    error_category=excluded.error_category,
                    error_message=excluded.error_message,
                    retry_count=excluded.retry_count,
                    fallback_used=excluded.fallback_used,
                    delivery_status=excluded.delivery_status,
                    metadata_json=excluded.metadata_json,
                    output_json=excluded.output_json,
                    langfuse_url=excluded.langfuse_url
                """,
                (
                    trace["trace_id"],
                    trace.get("langfuse_trace_id"),
                    trace["name"],
                    trace.get("workflow"),
                    trace.get("session_id"),
                    trace.get("user_id"),
                    trace.get("requested_provider"),
                    trace.get("requested_model"),
                    trace.get("provider"),
                    trace.get("model"),
                    trace["status"],
                    1 if trace.get("is_fault_injection") else 0,
                    trace["start_time"],
                    trace.get("end_time"),
                    trace.get("duration_ms"),
                    trace.get("llm_latency_ms"),
                    trace.get("input_tokens"),
                    trace.get("output_tokens"),
                    trace.get("total_tokens"),
                    trace.get("reasoning_tokens"),
                    trace.get("cached_tokens"),
                    trace.get("estimated_cost_usd"),
                    trace.get("prompt_name"),
                    trace.get("prompt_version"),
                    trace.get("error_category"),
                    trace.get("error_message"),
                    trace.get("retry_count", 0),
                    1 if trace.get("fallback_used") else 0,
                    trace.get("delivery_status", "pending"),
                    json.dumps(trace.get("metadata"))
                    if trace.get("metadata") is not None
                    else None,
                    json.dumps(trace.get("input")) if trace.get("input") is not None else None,
                    json.dumps(trace.get("output")) if trace.get("output") is not None else None,
                    trace.get("langfuse_url"),
                    trace.get("created_at") or utcnow_iso(),
                ),
            )

    def save_observation(self, obs: dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO observations (
                    observation_id, trace_id, parent_observation_id, name, obs_type,
                    provider, model, status, start_time, end_time, duration_ms,
                    input_tokens, output_tokens, total_tokens, reasoning_tokens, cached_tokens,
                    level, status_message, input_json, output_json, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    obs["observation_id"],
                    obs["trace_id"],
                    obs.get("parent_observation_id"),
                    obs["name"],
                    obs["obs_type"],
                    obs.get("provider"),
                    obs.get("model"),
                    obs["status"],
                    obs["start_time"],
                    obs.get("end_time"),
                    obs.get("duration_ms"),
                    obs.get("input_tokens"),
                    obs.get("output_tokens"),
                    obs.get("total_tokens"),
                    obs.get("reasoning_tokens"),
                    obs.get("cached_tokens"),
                    obs.get("level", "DEFAULT"),
                    obs.get("status_message"),
                    json.dumps(obs.get("input")) if obs.get("input") is not None else None,
                    json.dumps(obs.get("output")) if obs.get("output") is not None else None,
                    json.dumps(obs.get("metadata")) if obs.get("metadata") is not None else None,
                ),
            )

    def update_trace_delivery_status(
        self, trace_id: str, delivery_status: str, langfuse_url: str | None = None
    ) -> None:
        with self._conn() as conn:
            if langfuse_url:
                conn.execute(
                    "UPDATE traces SET delivery_status = ?, langfuse_url = ? WHERE trace_id = ?",
                    (delivery_status, langfuse_url, trace_id),
                )
            else:
                conn.execute(
                    "UPDATE traces SET delivery_status = ? WHERE trace_id = ?",
                    (delivery_status, trace_id),
                )

    def _row_to_trace(self, r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        for field, target in (
            ("metadata_json", "metadata"),
            ("input_json", "input"),
            ("output_json", "output"),
        ):
            raw = d.pop(field, None)
            d[target] = json.loads(raw) if raw else None
        d["fallback_used"] = bool(d.get("fallback_used"))
        d["is_fault_injection"] = bool(d.get("is_fault_injection"))
        return d

    def _row_to_obs(self, r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        for field, target in (
            ("metadata_json", "metadata"),
            ("input_json", "input"),
            ("output_json", "output"),
        ):
            raw = d.pop(field, None)
            d[target] = json.loads(raw) if raw else None
        return d

    def list_traces(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        provider: str | None = None,
        model: str | None = None,
        workflow: str | None = None,
        session_id: str | None = None,
        status: str | None = None,
        prompt_version: int | None = None,
        hours: int | None = None,
        search: str | None = None,
        include_fault_injection: bool | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if include_fault_injection is False:
            clauses.append("is_fault_injection = 0")
        elif include_fault_injection is True:
            clauses.append("is_fault_injection = 1")
        if provider:
            clauses.append("provider = ?")
            params.append(provider)
        if model:
            clauses.append("model = ?")
            params.append(model)
        if workflow:
            clauses.append("workflow = ?")
            params.append(workflow)
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if prompt_version is not None:
            clauses.append("prompt_version = ?")
            params.append(prompt_version)
        if hours is not None:
            cutoff = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
            clauses.append("created_at >= ?")
            params.append(cutoff)
        if search:
            clauses.append(
                "(trace_id LIKE ? OR name LIKE ? OR workflow LIKE ? OR session_id LIKE ?)"
            )
            like = f"%{search}%"
            params.extend([like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM traces {where_sql} ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_trace(r) for r in rows]

    def get_trace_detail(self, trace_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM traces WHERE trace_id = ?", (trace_id,)).fetchone()
            if row is None:
                return None
            trace = self._row_to_trace(row)
            obs_rows = conn.execute(
                "SELECT * FROM observations WHERE trace_id = ? ORDER BY start_time ASC",
                (trace_id,),
            ).fetchall()
            trace["observations"] = [self._row_to_obs(o) for o in obs_rows]
            return trace

    def get_provider_attempt_stats(self, trace_ids: list[str]) -> dict[str, int]:
        """Count total provider LLM attempts and failed attempts for a set of traces."""
        if not trace_ids:
            return {"total_attempts": 0, "failed_attempts": 0}
        placeholders = ",".join("?" for _ in trace_ids)
        sql = (
            f"SELECT COUNT(*) AS total, "
            f"SUM(CASE WHEN status = 'error' OR level = 'ERROR' THEN 1 ELSE 0 END) AS failed "
            f"FROM observations WHERE obs_type = 'generation' AND trace_id IN ({placeholders})"
        )
        with self._conn() as conn:
            row = conn.execute(sql, trace_ids).fetchone()
            return {
                "total_attempts": int(row["total"] or 0),
                "failed_attempts": int(row["failed"] or 0),
            }

    # --- Durable Telemetry Queue ---
    def enqueue_telemetry(
        self,
        *,
        trace_id: str,
        idempotency_key: str,
        payload: dict[str, Any],
        status: str = "pending",
        last_error: str | None = None,
    ) -> str:
        item_id = str(uuid.uuid4())
        now = utcnow_iso()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO telemetry_queue
                (id, trace_id, idempotency_key, payload_json, status, attempts, next_retry_at, last_error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                ON CONFLICT(idempotency_key) DO UPDATE SET
                    status=excluded.status,
                    last_error=excluded.last_error,
                    updated_at=excluded.updated_at
                """,
                (
                    item_id,
                    trace_id,
                    idempotency_key,
                    json.dumps(payload),
                    status,
                    now,
                    last_error,
                    now,
                    now,
                ),
            )
        return item_id

    def get_pending_telemetry(self, limit: int = 20) -> list[dict[str, Any]]:
        now = utcnow_iso()
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM telemetry_queue
                WHERE status IN ('pending', 'exported', 'failed_delivery')
                  AND (next_retry_at IS NULL OR next_retry_at <= ?)
                  AND attempts < 6
                ORDER BY created_at ASC LIMIT ?
                """,
                (now, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_telemetry_item(
        self,
        *,
        item_id: str,
        status: str,
        attempts: int,
        next_retry_at: str | None = None,
        last_error: str | None = None,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE telemetry_queue
                SET status = ?, attempts = ?, next_retry_at = ?, last_error = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, attempts, next_retry_at, last_error, utcnow_iso(), item_id),
            )

    def get_telemetry_stats(self) -> dict[str, int]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT delivery_status, COUNT(*) as cnt FROM traces GROUP BY delivery_status"
            ).fetchall()
            counts = {r["delivery_status"]: r["cnt"] for r in rows}
            queue_rows = conn.execute(
                "SELECT status, COUNT(*) as cnt FROM telemetry_queue GROUP BY status"
            ).fetchall()
            q_counts = {r["status"]: r["cnt"] for r in queue_rows}
            return {
                "pending": counts.get("pending", 0),
                "exported": counts.get("exported", 0),
                "confirmed_in_langfuse": counts.get("confirmed_in_langfuse", 0),
                "failed_delivery": counts.get("failed_delivery", 0),
                "queue_pending": q_counts.get("pending", 0) + q_counts.get("failed_delivery", 0),
            }

    # --- Prompts ---
    def save_prompt(
        self,
        *,
        name: str,
        prompt_text: str,
        config: dict[str, Any] | None = None,
        labels: list[str] | None = None,
        commit_message: str | None = None,
        sync_status: str = "local_only",
        langfuse_version: int | None = None,
    ) -> dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS max_v FROM prompts WHERE name = ?",
                (name,),
            ).fetchone()
            next_v = int(row["max_v"]) + 1
            prompt_id = str(uuid.uuid4())
            now = utcnow_iso()
            conn.execute(
                """
                INSERT INTO prompts
                (id, name, version, prompt_text, config_json, labels_json, commit_message, sync_status, langfuse_version, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    prompt_id,
                    name,
                    next_v,
                    prompt_text,
                    json.dumps(config) if config is not None else None,
                    json.dumps(labels or []),
                    commit_message,
                    sync_status,
                    langfuse_version,
                    now,
                ),
            )
            return {
                "id": prompt_id,
                "name": name,
                "version": next_v,
                "prompt_text": prompt_text,
                "config": config,
                "labels": labels or [],
                "commit_message": commit_message,
                "sync_status": sync_status,
                "langfuse_version": langfuse_version,
                "created_at": now,
            }

    def list_prompts(self, name: str | None = None) -> list[dict[str, Any]]:
        with self._conn() as conn:
            if name:
                rows = conn.execute(
                    "SELECT * FROM prompts WHERE name = ? ORDER BY version DESC", (name,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM prompts ORDER BY name ASC, version DESC"
                ).fetchall()
            res = []
            for r in rows:
                d = dict(r)
                d["config"] = json.loads(d.pop("config_json")) if d.get("config_json") else None
                d["labels"] = json.loads(d.pop("labels_json")) if d.get("labels_json") else []
                res.append(d)
            return res

    def get_prompt_version(self, name: str, version: int | None = None) -> dict[str, Any] | None:
        with self._conn() as conn:
            if version is not None:
                r = conn.execute(
                    "SELECT * FROM prompts WHERE name = ? AND version = ?", (name, version)
                ).fetchone()
            else:
                r = conn.execute(
                    "SELECT * FROM prompts WHERE name = ? ORDER BY version DESC LIMIT 1", (name,)
                ).fetchone()
            if r is None:
                return None
            d = dict(r)
            d["config"] = json.loads(d.pop("config_json")) if d.get("config_json") else None
            d["labels"] = json.loads(d.pop("labels_json")) if d.get("labels_json") else []
            return d

    # --- Evaluations ---
    def save_eval_run(self, run: dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO eval_runs (
                    run_id, name, dataset_name, provider, model, prompt_name, prompt_version,
                    total_tasks, completed_tasks, success_rate, avg_latency_ms, total_tokens,
                    estimated_cost_usd, metrics_json, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    completed_tasks=excluded.completed_tasks,
                    success_rate=excluded.success_rate,
                    avg_latency_ms=excluded.avg_latency_ms,
                    total_tokens=excluded.total_tokens,
                    estimated_cost_usd=excluded.estimated_cost_usd,
                    metrics_json=excluded.metrics_json,
                    status=excluded.status
                """,
                (
                    run["run_id"],
                    run["name"],
                    run["dataset_name"],
                    run["provider"],
                    run["model"],
                    run.get("prompt_name"),
                    run.get("prompt_version"),
                    run["total_tasks"],
                    run.get("completed_tasks", 0),
                    run.get("success_rate"),
                    run.get("avg_latency_ms"),
                    run.get("total_tokens"),
                    run.get("estimated_cost_usd"),
                    json.dumps(run.get("metrics")) if run.get("metrics") is not None else None,
                    run["status"],
                    run.get("created_at") or utcnow_iso(),
                ),
            )

    def save_eval_result(self, result: dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO eval_results (
                    id, run_id, task_id, category, trace_id, passed, deterministic_scores_json,
                    judge_scores_json, latency_ms, input_tokens, output_tokens, estimated_cost_usd,
                    output_text, error_message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.get("id") or str(uuid.uuid4()),
                    result["run_id"],
                    result["task_id"],
                    result["category"],
                    result.get("trace_id"),
                    1 if result["passed"] else 0,
                    json.dumps(result["deterministic_scores"]),
                    json.dumps(result.get("judge_scores"))
                    if result.get("judge_scores") is not None
                    else None,
                    result.get("latency_ms"),
                    result.get("input_tokens"),
                    result.get("output_tokens"),
                    result.get("estimated_cost_usd"),
                    result.get("output_text"),
                    result.get("error_message"),
                    result.get("created_at") or utcnow_iso(),
                ),
            )

    def list_eval_runs(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM eval_runs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["metrics"] = json.loads(d.pop("metrics_json")) if d.get("metrics_json") else None
                out.append(d)
            return out

    def get_eval_run_detail(self, run_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            r = conn.execute("SELECT * FROM eval_runs WHERE run_id = ?", (run_id,)).fetchone()
            if r is None:
                return None
            d = dict(r)
            d["metrics"] = json.loads(d.pop("metrics_json")) if d.get("metrics_json") else None
            res_rows = conn.execute(
                "SELECT * FROM eval_results WHERE run_id = ? ORDER BY task_id ASC", (run_id,)
            ).fetchall()
            results = []
            for rr in res_rows:
                rd = dict(rr)
                rd["passed"] = bool(rd["passed"])
                rd["deterministic_scores"] = json.loads(rd.pop("deterministic_scores_json"))
                rd["judge_scores"] = (
                    json.loads(rd.pop("judge_scores_json")) if rd.get("judge_scores_json") else None
                )
                results.append(rd)
            d["results"] = results
            return d

    # --- Alerts ---
    def list_alert_rules(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM alert_rules ORDER BY created_at ASC").fetchall()
            return [{**dict(r), "enabled": bool(r["enabled"])} for r in rows]

    def upsert_alert_rule(self, rule: dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO alert_rules (rule_id, name, metric, threshold, comparison, severity, enabled, window_minutes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rule_id) DO UPDATE SET
                    name=excluded.name,
                    metric=excluded.metric,
                    threshold=excluded.threshold,
                    comparison=excluded.comparison,
                    severity=excluded.severity,
                    enabled=excluded.enabled,
                    window_minutes=excluded.window_minutes
                """,
                (
                    rule["rule_id"],
                    rule["name"],
                    rule["metric"],
                    rule["threshold"],
                    rule.get("comparison", "gt"),
                    rule.get("severity", "warning"),
                    1 if rule.get("enabled", True) else 0,
                    rule.get("window_minutes", 60),
                    rule.get("created_at") or utcnow_iso(),
                ),
            )

    def create_alert(self, alert: dict[str, Any]) -> dict[str, Any]:
        alert_id = alert.get("alert_id") or str(uuid.uuid4())
        now = utcnow_iso()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO alerts
                (alert_id, rule_id, rule_name, severity, metric, triggering_value, threshold, message, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
                """,
                (
                    alert_id,
                    alert["rule_id"],
                    alert["rule_name"],
                    alert["severity"],
                    alert["metric"],
                    alert["triggering_value"],
                    alert["threshold"],
                    alert["message"],
                    now,
                ),
            )
        return {
            **alert,
            "alert_id": alert_id,
            "status": "active",
            "acknowledged_at": None,
            "created_at": now,
        }

    def list_alerts(self, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._conn() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM alerts WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM alerts ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
            return [dict(r) for r in rows]

    def acknowledge_alert(self, alert_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE alerts SET status = 'acknowledged', acknowledged_at = ? WHERE alert_id = ?",
                (utcnow_iso(), alert_id),
            )
            return cur.rowcount > 0
