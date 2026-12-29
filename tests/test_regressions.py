"""Regression tests for evidence validation, analytics separation, pricing, and privacy."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from backend.analytics import compute_analytics
from backend.config import Settings, get_settings
from backend.data.synthetic_kb import SUPPORT_POLICIES
from backend.providers import GenerationResult, ProviderManager
from backend.storage import Storage
from backend.tracing import TelemetryManager
from backend.validation import (
    assess_refund_ticket,
    normalize_hyphens,
    validate_citations,
    validate_support_response,
)
from backend.workflows import WorkflowRunner


def test_unicode_hyphen_normalization_in_citations() -> None:
    text = "According to [POL\u2011REFUND\u201301] and [KB\u2014ARCH\u221201], this applies."
    assert normalize_hyphens(text) == "According to [POL-REFUND-01] and [KB-ARCH-01], this applies."
    cit = validate_citations(text, ["POL-REFUND-01", "KB-ARCH-01"])
    assert cit["valid"] is True
    assert cit["cited_ids"] == ["POL-REFUND-01", "KB-ARCH-01"]


def test_reject_unsupported_claims_even_with_valid_citation() -> None:
    # Missing API usage + recurring billing date only -> deterministic outcome is clarification_required
    resp = "You are eligible for a full refund under [POL-REFUND-01]."
    val = validate_support_response(
        query="My recurring monthly renewal was 5 days ago. Can I get a refund?",
        response_text=resp,
        retrieved_policies=[SUPPORT_POLICIES[0]],
    )
    assert val["citation_validity"]["valid"] is True
    assert val["factual_grounding"]["passed"] is False
    assert val["grounding_status"] == "unsupported"
    assert val["grounded"] is False


def test_recurring_vs_initial_purchase_and_duplicate_charge_checks() -> None:
    # 1. Initial purchase & subscription start
    eligible_initial = assess_refund_ticket(
        "My initial purchase of the monthly plan was 5 calendar days ago and I used 400 requests."
    )
    assert eligible_initial["days_since_initial_purchase"] == 5
    assert eligible_initial["deterministic_outcome"] == "eligible"

    eligible_start = assess_refund_ticket(
        "I started my subscription on the annual plan 10 days ago."
    )
    assert eligible_start["days_since_initial_purchase"] == 10
    assert eligible_start["deterministic_outcome"] == "eligible"

    # 2. Recurring charges
    recurring = assess_refund_ticket(
        "My recurring monthly renewal was 5 days ago and I used 200 requests."
    )
    assert recurring["mentions_recurring_billing_only"] is True
    assert recurring["days_since_initial_purchase"] is None
    assert any("initial purchase" in m for m in recurring["missing_fields"])
    assert recurring["deterministic_outcome"] == "clarification_required"

    # 3. Duplicate charges (exact reported bug query)
    dup_exact = assess_refund_ticket(
        "I was charged twice on my monthly plan 5 days ago and used 400 requests. Can I get a refund?"
    )
    assert dup_exact["mentions_duplicate_charge"] is True
    assert dup_exact["days_since_initial_purchase"] is None
    assert any("initial purchase" in m for m in dup_exact["missing_fields"])
    assert dup_exact["deterministic_outcome"] == "not_covered_by_policy"

    # 4. Ambiguous dates (day count not tied to original purchase or subscription start)
    ambiguous = assess_refund_ticket(
        "I had a billing issue on my monthly plan 5 days ago and used 400 requests."
    )
    assert ambiguous["days_since_initial_purchase"] is None
    assert any("initial purchase" in m for m in ambiguous["missing_fields"])
    assert ambiguous["deterministic_outcome"] == "clarification_required"

    # 5. Contradictory dates & plans
    contradiction = assess_refund_ticket(
        "On my monthly and annual plan purchased 5 days ago and 25 days ago with 100 requests."
    )
    assert contradiction["days_since_initial_purchase"] is None
    assert len(contradiction["contradictions"]) >= 2
    assert contradiction["deterministic_outcome"] == "clarification_required"


@pytest.mark.asyncio
async def test_bounded_regeneration_when_validation_fails(tmp_path: Path) -> None:
    settings = Settings(
        TRACEPILOT_DB_PATH=str(tmp_path / "regen.db"),
        TRACEPILOT_EXTERNAL_AI_CONSENT=True,
        GROQ_API_KEY="dummy-groq-test-key",
        LANGFUSE_PUBLIC_KEY="",
        LANGFUSE_SECRET_KEY="",
    )
    storage = Storage(settings.resolved_db_path)
    telemetry = TelemetryManager(settings, storage)
    providers = ProviderManager(settings, telemetry)
    workflows = WorkflowRunner(telemetry, providers)

    bad_draft = GenerationResult(
        text="You are eligible for a full refund under [POL-REFUND-01].",
        provider="groq",
        model="openai/gpt-oss-20b",
        input_tokens=50,
        output_tokens=15,
        total_tokens=65,
        reasoning_tokens=None,
        cached_tokens=None,
        finish_reason="stop",
        truncated=False,
        retry_count=0,
        fallback_used=False,
    )
    good_regen = GenerationResult(
        text=(
            "POL-REFUND-01 does not cover duplicate-charge billing disputes; it only covers initial "
            "monthly purchases within 14 days (<10,000 requests) or annual plans within 30 days. "
            "Please clarify your billing dispute with support [POL-REFUND-01]."
        ),
        provider="groq",
        model="openai/gpt-oss-20b",
        input_tokens=80,
        output_tokens=40,
        total_tokens=120,
        reasoning_tokens=None,
        cached_tokens=None,
        finish_reason="stop",
        truncated=False,
        retry_count=0,
        fallback_used=False,
    )

    with patch.object(providers, "generate", new=AsyncMock(side_effect=[bad_draft, good_regen])):
        with telemetry.start_trace(
            name="test.regen",
            workflow="support_agent",
            requested_provider="groq",
            requested_model="openai/gpt-oss-20b",
        ) as t_ctx:
            result = await workflows.run_support_agent(
                query="I was double-charged on my monthly plan.",
                provider="groq",
            )
            trace_id = t_ctx["trace_id"]

    assert result["regenerated"] is True
    assert result["validation"]["grounding_status"] == "supported"
    detail = storage.get_trace_detail(trace_id)
    assert detail is not None
    assert any(o["name"] == "support.regenerate_response" for o in detail["observations"])


def test_analytics_separates_fault_injection_and_requested_provider(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "analytics_sep.db")
    storage.save_trace(
        {
            "trace_id": "live-1",
            "name": "wf",
            "workflow": "support_agent",
            "requested_provider": "groq",
            "requested_model": "openai/gpt-oss-20b",
            "provider": "gemini",
            "model": "gemini-3.5-flash-lite",
            "status": "success",
            "is_fault_injection": False,
            "start_time": "2026-12-29T10:00:00+00:00",
            "duration_ms": 250.0,
            "fallback_used": True,
            "created_at": "2026-12-29T10:00:00+00:00",
        }
    )
    storage.save_trace(
        {
            "trace_id": "fi-1",
            "name": "wf",
            "workflow": "support_agent",
            "requested_provider": "groq",
            "provider": "groq",
            "status": "error",
            "is_fault_injection": True,
            "error_category": "FaultInjectionError",
            "start_time": "2026-12-29T10:01:00+00:00",
            "duration_ms": 50.0,
            "created_at": "2026-12-29T10:01:00+00:00",
        }
    )

    summary = compute_analytics(storage, include_fault_injection=False)
    assert summary["sample_size"] == 1
    assert summary["fault_injection_count"] == 1
    assert summary["low_sample_size"] is True
    assert "Low sample size" in summary["sample_size_label"]
    assert summary["workflow_failures"] == 0
    assert summary["by_requested_vs_actual"][0]["requested_provider"] == "groq"
    assert summary["by_requested_vs_actual"][0]["actual_provider"] == "gemini"


def test_pricing_verified_flags(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "pricing.db")
    entries = {p.model_id: p for p in storage.list_pricing()}
    assert entries["openai/gpt-oss-20b"].pricing_verified is True
    assert entries["openai/gpt-oss-20b"].input_price_per_1m == 0.17
    assert entries["gemini-3.5-flash-lite"].pricing_verified is True
    assert entries["gemini-3.5-flash-lite"].output_price_per_1m == 2.50


@pytest.mark.asyncio
async def test_live_metadata_only_privacy_readback(tmp_path: Path) -> None:
    base_settings = get_settings()
    if not base_settings.langfuse_public_key or not base_settings.langfuse_secret_key:
        pytest.skip("Langfuse keys not configured")

    db_path = tmp_path / "privacy_lf.db"
    settings = base_settings.model_copy(
        update={
            "db_path": str(db_path),
            "metadata_only_tracing": True,
        }
    )
    storage = Storage(db_path)
    telemetry = TelemetryManager(settings, storage)
    health = telemetry.check_langfuse_health()
    if not (health["reachable"] and health["authenticated"]):
        pytest.skip(f"Local Langfuse not reachable: {health['detail']}")

    secret_marker = "gsk_" + ("dummy" * 5)
    pii_marker = "alice.private@example.com"
    prompt_marker = "CONFIDENTIAL_PROMPT_BODY_XYZ"

    with telemetry.start_trace(
        name="privacy.readback.test",
        workflow="support_agent",
        input_data={"query": f"{prompt_marker} {pii_marker} {secret_marker}"},
    ) as t_ctx:
        t_ctx["output"] = {"answer": f"Response for {pii_marker}"}
        trace_id = t_ctx["trace_id"]

    telemetry.flush()
    obs_list = []
    for _ in range(12):
        pages = list(telemetry.client.iter_observation_pages(trace_id=trace_id, limit=5))
        if pages and pages[0].data:
            obs_list = pages[0].data
            break
        await asyncio.sleep(1.5)

    assert len(obs_list) >= 1
    serialized = str([o.model_dump() if hasattr(o, "model_dump") else o for o in obs_list])
    assert prompt_marker not in serialized
    assert pii_marker not in serialized
    assert secret_marker not in serialized
    telemetry.shutdown()
