"""Real Docker-based Langfuse integration test (skips only if Langfuse is not reachable)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.config import get_settings
from backend.providers import ProviderManager
from backend.storage import Storage
from backend.tracing import TelemetryManager
from backend.workflows import WorkflowRunner


@pytest.mark.asyncio
async def test_live_docker_langfuse_ingestion_and_readback(tmp_path: Path) -> None:
    base_settings = get_settings()
    if not base_settings.langfuse_public_key or not base_settings.langfuse_secret_key:
        pytest.skip("LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY not configured")

    db_path = tmp_path / "live_lf.db"
    settings = base_settings.model_copy(
        update={
            "db_path": str(db_path),
            "external_ai_consent": False,
            "metadata_only_tracing": True,
        }
    )
    storage = Storage(db_path)
    telemetry = TelemetryManager(settings, storage)
    health = telemetry.check_langfuse_health()
    if not (health["reachable"] and health["authenticated"]):
        pytest.skip(f"Local Langfuse not reachable/authenticated: {health['detail']}")

    providers = ProviderManager(settings, telemetry)
    workflows = WorkflowRunner(telemetry, providers)

    # 1. Create prompt in Langfuse
    lf_prompt = telemetry.client.create_prompt(
        name="tracepilot-integration-prompt",
        prompt="Integration test prompt",
        type="text",
        labels=["production"],
    )
    assert lf_prompt.version >= 1

    # 2. Execute real LangGraph workflow with nested observations
    with telemetry.start_trace(
        name="integration.langfuse.verify",
        workflow="ops_analysis_agent",
        session_id="integration-sess",
        user_id="integration-user",
        prompt_name="tracepilot-integration-prompt",
        prompt_version=lf_prompt.version,
        input_data={"query": "Integration test"},
    ) as t_ctx:
        result = await workflows.run_ops_analysis_agent(
            query="Verify calculator and nested spans",
            provider="groq",
            allow_fallback=False,
        )
        t_ctx["output"] = result
        trace_id = t_ctx["trace_id"]

    # 3. Record evaluation score on the trace
    assert telemetry.record_score(
        trace_id=trace_id,
        name="integration_check",
        value=1.0,
        data_type="NUMERIC",
        comment="Verified by live Docker integration test",
    )
    telemetry.flush()

    # 4. Poll Langfuse readback API (ClickHouse ingestion is async)
    confirmed = False
    last_err = None
    for _ in range(15):
        ok, last_err = telemetry.verify_trace_in_langfuse(trace_id)
        if ok:
            confirmed = True
            break
        await asyncio.sleep(1.5)

    assert confirmed, f"Trace {trace_id} not confirmed in Langfuse readback: {last_err}"
    storage.update_trace_delivery_status(trace_id, "confirmed_in_langfuse")

    # 5. Verify persistence across restart (new Storage instance on same SQLite DB)
    restarted_storage = Storage(db_path)
    persisted = restarted_storage.get_trace_detail(trace_id)
    assert persisted is not None
    assert persisted["delivery_status"] == "confirmed_in_langfuse"
    assert persisted["prompt_version"] == lf_prompt.version
    assert len(persisted["observations"]) >= 4
    telemetry.shutdown()
