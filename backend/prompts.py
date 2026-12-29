"""Prompt management integrating Langfuse Prompt APIs with local fallback labeling."""

from __future__ import annotations

from typing import Any

from backend.storage import Storage
from backend.tracing import TelemetryManager


class PromptManager:
    """Manages versioned prompts synced with Langfuse when available, or labeled local_only."""

    def __init__(self, storage: Storage, telemetry: TelemetryManager) -> None:
        self.storage = storage
        self.telemetry = telemetry
        self._seed_default_prompts()

    def _seed_default_prompts(self) -> None:
        existing = self.storage.list_prompts()
        if existing:
            return
        defaults = [
            (
                "support-agent-system",
                (
                    "You are a factual customer support agent. Answer strictly using the provided "
                    "support policies and cite policy IDs with ASCII hyphens like [POL-REFUND-01]. "
                    "For refunds: distinguish initial purchase date from recurring billing/renewal dates, "
                    "do NOT assume duplicate-charge refund eligibility (not covered by POL-REFUND-01), "
                    "and request clarification if plan type, initial purchase date, or API usage is missing "
                    "or contradictory."
                ),
                {"temperature": 0.2},
                "Grounded support prompt with strict refund & citation rules",
            ),
            (
                "research-agent-system",
                "You are a technical research assistant. Answer the question using only the provided knowledge base documents and include inline citations such as [KB-ARCH-01].",
                {"temperature": 0.2},
                "Initial citation-grounded research prompt",
            ),
            (
                "ops-analysis-system",
                "You are an operations analyst. Produce a concise executive summary using the exact calculated operational metrics provided. Include total_requests, error_rate_pct, and total_estimated_cost_usd.",
                {"temperature": 0.1},
                "Initial operational summary prompt",
            ),
        ]
        for name, text, cfg, msg in defaults:
            self.create_prompt(
                name=name,
                prompt_text=text,
                config=cfg,
                labels=["production"],
                commit_message=msg,
            )

    def create_prompt(
        self,
        *,
        name: str,
        prompt_text: str,
        config: dict[str, Any] | None = None,
        labels: list[str] | None = None,
        commit_message: str | None = None,
    ) -> dict[str, Any]:
        sync_status = "local_only"
        langfuse_version: int | None = None
        client = self.telemetry.client

        if client is not None:
            try:
                lf_prompt = client.create_prompt(
                    name=name,
                    prompt=prompt_text,
                    type="text",
                    config=config or {},
                    labels=labels or [],
                    commit_message=commit_message,
                )
                sync_status = "langfuse_synced"
                langfuse_version = getattr(lf_prompt, "version", None)
            except Exception:
                sync_status = "local_only"

        return self.storage.save_prompt(
            name=name,
            prompt_text=prompt_text,
            config=config,
            labels=labels,
            commit_message=commit_message,
            sync_status=sync_status,
            langfuse_version=langfuse_version,
        )

    def list_prompts(self, name: str | None = None) -> list[dict[str, Any]]:
        return self.storage.list_prompts(name=name)

    def get_prompt(self, name: str, version: int | None = None) -> dict[str, Any] | None:
        local = self.storage.get_prompt_version(name=name, version=version)
        if local is not None:
            return local
        client = self.telemetry.client
        if client is not None:
            try:
                lf_prompt = client.get_prompt(name, version=version, type="text")
                return {
                    "name": lf_prompt.name,
                    "version": lf_prompt.version,
                    "prompt_text": lf_prompt.prompt,
                    "config": getattr(lf_prompt, "config", None),
                    "labels": getattr(lf_prompt, "labels", []),
                    "sync_status": "langfuse_synced",
                    "langfuse_version": lf_prompt.version,
                }
            except Exception:
                return None
        return None

    def compare_versions(self, name: str, version_a: int, version_b: int) -> dict[str, Any] | None:
        pa = self.storage.get_prompt_version(name, version_a)
        pb = self.storage.get_prompt_version(name, version_b)
        if pa is None or pb is None:
            return None
        return {
            "name": name,
            "version_a": pa,
            "version_b": pb,
            "char_delta": len(pb["prompt_text"]) - len(pa["prompt_text"]),
        }
