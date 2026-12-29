"""Configurable provider pricing registry and estimated cost calculation."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelPricing:
    model_id: str
    provider: str
    input_price_per_1m: float
    output_price_per_1m: float
    currency: str
    pricing_date: str
    pricing_source: str
    pricing_verified: bool = False


DEFAULT_PRICING_ENTRIES: list[ModelPricing] = [
    ModelPricing(
        model_id="openai/gpt-oss-20b",
        provider="groq",
        input_price_per_1m=0.17,
        output_price_per_1m=0.36,
        currency="USD",
        pricing_date="2026-12-29",
        pricing_source="https://groq.com/pricing (verified 2026-12-29)",
        pricing_verified=True,
    ),
    ModelPricing(
        model_id="gemini-3.5-flash-lite",
        provider="gemini",
        input_price_per_1m=0.30,
        output_price_per_1m=2.50,
        currency="USD",
        pricing_date="2026-12-29",
        pricing_source="https://ai.google.dev/gemini-api/docs/pricing (paid tier, verified 2026-12-29)",
        pricing_verified=True,
    ),
]


def estimate_cost(
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    pricing: ModelPricing | None,
) -> float | None:
    """Compute estimated cost in USD from actual input/output tokens.

    Reasoning and cached tokens are NOT added on top of input/output tokens
    to avoid double-counting. Returns None when tokens or pricing are missing.
    """
    if pricing is None or input_tokens is None or output_tokens is None:
        return None
    if input_tokens < 0 or output_tokens < 0:
        return None
    input_cost = (input_tokens / 1_000_000.0) * pricing.input_price_per_1m
    output_cost = (output_tokens / 1_000_000.0) * pricing.output_price_per_1m
    return round(input_cost + output_cost, 8)
