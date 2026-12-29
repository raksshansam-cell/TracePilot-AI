"""Unit tests for security, pricing, analytics, evaluations, alerts, and telemetry queue."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.alerts import AlertEngine
from backend.analytics import compute_analytics, percentile
from backend.config import Settings
from backend.evaluations import evaluate_task_deterministically
from backend.pricing import ModelPricing, estimate_cost
from backend.security import (
    apply_telemetry_privacy,
    redact_secrets,
    sanitize_error_message,
    sanitize_value,
)
from backend.storage import Storage
from backend.tracing import TelemetryManager


def test_secret_redaction_and_error_sanitization() -> None:
    dummy_groq = "gsk_" + ("dummy" * 5)
    dummy_lf = "sk-lf-" + ("dummy" * 4)
    dummy_gemini = "AIza" + ("DummyTest" * 3)
    raw = f"Authorization: Bearer {dummy_groq} failed with {dummy_lf}"
    redacted = redact_secrets(raw, extra_secrets=["my-custom-dummy-secret"])
    assert dummy_groq not in redacted
    assert dummy_lf not in redacted
    assert "[REDACTED]" in redacted

    err_msg = sanitize_error_message(RuntimeError(f"{dummy_gemini} leaked"))
    assert dummy_gemini not in err_msg

    nested = sanitize_value(
        {"api_key": "secret123", "input_tokens": 42, "email": "alice@example.com"}
    )
    assert nested["api_key"] == "[REDACTED]"
    assert nested["input_tokens"] == 42
    assert nested["email"] == "[MASKED_EMAIL]"


def test_metadata_only_privacy_mode() -> None:
    payload = {"query": "Sensitive user prompt", "doc": "Confidential"}
    meta_only = apply_telemetry_privacy(payload, metadata_only=True)
    assert meta_only["redacted"] is True
    assert meta_only["mode"] == "metadata_only"
    assert "Sensitive user prompt" not in str(meta_only)


def test_cost_calculation_avoids_double_counting() -> None:
    pricing = ModelPricing(
        model_id="test-model",
        provider="groq",
        input_price_per_1m=1.0,
        output_price_per_1m=2.0,
        currency="USD",
        pricing_date="2026-01-01",
        pricing_source="test",
    )
    cost = estimate_cost(input_tokens=1_000_000, output_tokens=500_000, pricing=pricing)
    assert cost == 2.0
    assert estimate_cost(input_tokens=None, output_tokens=100, pricing=pricing) is None
    assert estimate_cost(input_tokens=100, output_tokens=100, pricing=None) is None


def test_latency_percentiles_and_analytics(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "test.db")
    assert percentile([], 95) is None
    assert percentile([10.0, 20.0, 30.0, 40.0, 50.0], 50) == 30.0
    assert percentile([10.0, 20.0, 30.0, 40.0, 50.0], 95) == 48.0

    for idx, dur in enumerate([100.0, 200.0, 300.0, 400.0]):
        storage.save_trace(
            {
                "trace_id": f"t-{idx}",
                "name": "wf",
                "workflow": "support_agent",
                "provider": "groq",
                "model": "openai/gpt-oss-20b",
                "status": "error" if idx == 3 else "success",
                "start_time": "2026-12-29T10:00:00+00:00",
                "duration_ms": dur,
                "llm_latency_ms": dur * 0.6,
                "input_tokens": 100,
                "output_tokens": 50,
                "total_tokens": 150,
                "reasoning_tokens": 10,
                "cached_tokens": 20,
                "estimated_cost_usd": 0.001,
                "retry_count": 1 if idx == 3 else 0,
                "fallback_used": idx == 3,
                "created_at": "2026-12-29T10:00:00+00:00",
            }
        )

    summary = compute_analytics(storage)
    assert summary["sample_size"] == 4
    assert summary["error_rate"] == 0.25
    assert summary["retry_rate"] == 0.25
    assert summary["fallback_rate"] == 0.25
    assert summary["tokens"]["total_tokens"] == 600
    assert summary["p50_latency_ms"] == 250.0


def test_deterministic_evaluators() -> None:
    ok_cls, s_cls = evaluate_task_deterministically(
        {"category": "support_classification", "expected": "billing"}, "billing"
    )
    assert ok_cls and s_cls["classification_accuracy"] == 1.0

    ok_json, s_json = evaluate_task_deterministically(
        {"category": "json_extraction", "required_keys": ["a", "b"], "expected_values": {"b": 2}},
        '```json\n{"a": "x", "b": 2}\n```',
    )
    assert ok_json and s_json["json_schema_validity"] == 1.0

    ok_abs, s_abs = evaluate_task_deterministically(
        {"category": "missing_evidence"}, "INSUFFICIENT_EVIDENCE"
    )
    assert ok_abs and s_abs["appropriate_abstention"] == 1.0


def test_alert_triggering_and_acknowledgement(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "alerts.db")
    for idx in range(4):
        storage.save_trace(
            {
                "trace_id": f"err-{idx}",
                "name": "wf",
                "status": "error",
                "start_time": "2026-12-29T10:00:00+00:00",
                "duration_ms": 9500.0,
                "delivery_status": "failed_delivery",
            }
        )
    engine = AlertEngine(storage)
    triggered = engine.evaluate_rules()
    assert len(triggered) >= 1
    alert_id = triggered[0]["alert_id"]
    assert storage.acknowledge_alert(alert_id) is True
    acked = storage.list_alerts(status="acknowledged")
    assert any(a["alert_id"] == alert_id for a in acked)


@pytest.mark.asyncio
async def test_async_context_propagation_and_telemetry_queue_recovery(tmp_path: Path) -> None:
    settings = Settings(
        TRACEPILOT_DB_PATH=str(tmp_path / "ctx.db"),
        LANGFUSE_PUBLIC_KEY="",
        LANGFUSE_SECRET_KEY="",
    )
    storage = Storage(settings.resolved_db_path)
    telemetry = TelemetryManager(settings, storage)

    async def child_work() -> None:
        with telemetry.start_observation(name="async.child", obs_type="tool") as obs:
            await asyncio.sleep(0.01)
            obs["output"] = {"ok": True}

    with telemetry.start_trace(name="parent.trace", workflow="support_agent") as t_ctx:
        with telemetry.start_observation(name="parent.span", obs_type="chain"):
            await child_work()
        trace_id = t_ctx["trace_id"]

    detail = storage.get_trace_detail(trace_id)
    assert detail is not None
    assert len(detail["observations"]) == 2
    obs_by_name = {o["name"]: o for o in detail["observations"]}
    assert (
        obs_by_name["async.child"]["parent_observation_id"]
        == obs_by_name["parent.span"]["observation_id"]
    )

    # Durable queue marks failed_delivery cleanly when Langfuse keys are absent
    q_res = await telemetry.process_telemetry_queue()
    assert q_res["processed"] >= 1
    stats = storage.get_telemetry_stats()
    assert stats["failed_delivery"] >= 1
