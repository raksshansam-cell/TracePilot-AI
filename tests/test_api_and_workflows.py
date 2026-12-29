"""Integration tests for FastAPI endpoints, LangGraph workflows, retries, fallback, and consent."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.providers import GenerationResult, ProviderError


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    settings = Settings(
        TRACEPILOT_DB_PATH=str(tmp_path / "api.db"),
        TRACEPILOT_EXTERNAL_AI_CONSENT=True,
        TRACEPILOT_EXTERNAL_LANGFUSE_CONSENT=False,
        TRACEPILOT_METADATA_ONLY_TRACING=True,
        GROQ_API_KEY="dummy-groq-test-key",
        GEMINI_API_KEY="dummy-gemini-test-key",
        LANGFUSE_PUBLIC_KEY="",
        LANGFUSE_SECRET_KEY="",
    )
    app = create_app(settings)
    with TestClient(app) as tc:
        yield tc


def test_health_and_privacy_consent_enforcement(tmp_path: Path) -> None:
    settings = Settings(
        TRACEPILOT_DB_PATH=str(tmp_path / "consent.db"),
        TRACEPILOT_EXTERNAL_AI_CONSENT=False,
        GROQ_API_KEY="dummy-groq-test-key",
        LANGFUSE_PUBLIC_KEY="",
        LANGFUSE_SECRET_KEY="",
    )
    app = create_app(settings)
    with TestClient(app) as tc:
        resp = tc.post(
            "/api/workflows/run",
            json={"workflow": "support_agent", "query": "Need refund", "provider": "groq"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["result"]["status"] == "partial_failure"
        assert "ConsentRequiredError" in data["result"]["error_message"]


def test_langgraph_workflow_with_mocked_provider_and_fallback(client: TestClient) -> None:
    async def fake_groq(**kwargs):
        raise ProviderError("RateLimitError", "429", retryable=False)

    async def fake_gemini(**kwargs):
        return GenerationResult(
            text="Eligible for full refund under [POL-REFUND-01].",
            provider="gemini",
            model="gemini-3.5-flash-lite",
            input_tokens=120,
            output_tokens=30,
            total_tokens=150,
            reasoning_tokens=None,
            cached_tokens=None,
            finish_reason="STOP",
            truncated=False,
            retry_count=0,
            fallback_used=True,
        )

    container = client.app.state.container
    with (
        patch.object(container.providers, "_call_groq", side_effect=fake_groq),
        patch.object(container.providers, "_call_gemini", side_effect=fake_gemini),
    ):
        resp = client.post(
            "/api/workflows/run",
            json={
                "workflow": "support_agent",
                "query": "I need a refund on my monthly plan. My initial purchase was 5 days ago and I used 400 requests.",
                "provider": "groq",
                "session_id": "sess-test-1",
                "prompt_name": "support-agent-system",
                "prompt_version": 1,
                "allow_fallback": True,
            },
        )
        assert resp.status_code == 200
        payload = resp.json()
        trace = payload["trace"]
        assert trace["status"] == "success"
        assert trace["fallback_used"] is True
        assert trace["provider"] == "gemini"
        assert trace["prompt_name"] == "support-agent-system"
        assert trace["prompt_version"] == 1
        assert trace["total_tokens"] == 150
        obs_types = {o["obs_type"] for o in trace["observations"]}
        assert {"span", "retriever", "agent", "fallback", "generation", "evaluator"}.issubset(
            obs_types
        )


def test_prompts_pricing_and_eval_endpoints(client: TestClient) -> None:
    # Prompts
    p_resp = client.post(
        "/api/prompts",
        json={"name": "custom-test-prompt", "prompt_text": "Be concise.", "commit_message": "v1"},
    )
    assert p_resp.status_code == 200
    assert p_resp.json()["version"] == 1
    assert p_resp.json()["sync_status"] == "local_only"

    # Pricing
    pr_resp = client.post(
        "/api/pricing",
        json={
            "model_id": "custom-model",
            "provider": "groq",
            "input_price_per_1m": 0.5,
            "output_price_per_1m": 1.5,
        },
    )
    assert pr_resp.status_code == 200

    # Eval dataset
    ds_resp = client.get("/api/evaluations/dataset")
    assert ds_resp.status_code == 200
    assert ds_resp.json()["count"] == 20

    # Mocked evaluation run
    container = client.app.state.container
    mock_res = GenerationResult(
        text="billing",
        provider="groq",
        model="openai/gpt-oss-20b",
        input_tokens=40,
        output_tokens=5,
        total_tokens=45,
        reasoning_tokens=None,
        cached_tokens=None,
        finish_reason="stop",
        truncated=False,
        retry_count=0,
        fallback_used=False,
    )
    with patch.object(container.providers, "generate", new=AsyncMock(return_value=mock_res)):
        ev_resp = client.post(
            "/api/evaluations/run",
            json={"name": "Unit Eval", "provider": "groq", "limit": 2},
        )
        assert ev_resp.status_code == 200
        ev_data = ev_resp.json()
        assert ev_data["completed_tasks"] == 2
        assert ev_data["status"] == "completed"
