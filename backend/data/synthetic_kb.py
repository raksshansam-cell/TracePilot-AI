"""Original fictional demonstration data for TracePilot AI workflows."""

from __future__ import annotations

SUPPORT_POLICIES: list[dict[str, str]] = [
    {
        "id": "POL-REFUND-01",
        "category": "billing",
        "title": "Standard Subscription Refund Policy",
        "content": (
            "Customers on monthly plans may request a full refund within 14 calendar days of initial purchase "
            "if total API usage is under 10,000 requests. Annual plans are eligible for a prorated refund "
            "within 30 calendar days. Refunds are processed to the original payment method within 5-7 business days."
        ),
    },
    {
        "id": "POL-RATE-02",
        "category": "technical",
        "title": "API Rate Limit & Quota Policy",
        "content": (
            "Starter tier workspaces allow 60 requests per minute (RPM) and 100,000 tokens per minute (TPM). "
            "Pro tier workspaces allow 600 RPM and 1,000,000 TPM. When HTTP 429 occurs, clients should honor "
            "the Retry-After header and apply exponential backoff with jitter."
        ),
    },
    {
        "id": "POL-SEC-03",
        "category": "security",
        "title": "Credential Rotation & Key Revocation",
        "content": (
            "Exposed API keys must be revoked immediately from Workspace Settings -> API Keys. "
            "Revocation takes effect globally within 30 seconds. Audit logs retain key usage metadata "
            "for 90 days without storing raw secret values."
        ),
    },
    {
        "id": "POL-SLA-04",
        "category": "account",
        "title": "Workspace Access & SSO Recovery",
        "content": (
            "Workspace owners can reset SAML SSO configurations using a verified recovery token. "
            "If all owners are locked out, identity verification requires two billing contacts to approve "
            "a temporary 24-hour bypass."
        ),
    },
]

KNOWLEDGE_BASE_DOCS: list[dict[str, str]] = [
    {
        "id": "KB-ARCH-01",
        "title": "Northstar Telemetry Pipeline Architecture",
        "content": (
            "Northstar Telemetry uses a two-stage ingestion pipeline: edge collectors batch OpenTelemetry "
            "spans every 2 seconds (max 20 spans per batch) and write to a local SQLite write-ahead log "
            "before forwarding to ClickHouse via the worker queue. Average ingestion lag is 1.4 seconds."
        ),
    },
    {
        "id": "KB-EVAL-02",
        "title": "Deterministic vs Model-Based Evaluation",
        "content": (
            "Deterministic evaluators verify exact schema validity, numerical tolerance (within 0.5%), "
            "citation presence, and abstention behavior without stochastic variance. Model-based judges "
            "supplement deterministic checks for open-ended clarity and helpfulness."
        ),
    },
    {
        "id": "KB-COST-03",
        "title": "Token Accounting & Cost Estimation Guidelines",
        "content": (
            "Estimated request costs are computed strictly from reported input_tokens and output_tokens "
            "multiplied by the configured per-million token rate. Reasoning tokens and cached tokens are "
            "tracked separately for observability and must not be double-counted on top of total_tokens."
        ),
    },
    {
        "id": "KB-FAIL-04",
        "title": "Multi-Provider Fallback & Circuit Breaking",
        "content": (
            "When a primary LLM provider returns HTTP 429 or 5xx, TracePilot retries up to 2 times with "
            "exponential backoff and jitter. If retries exhaust, traffic can fail over to a secondary "
            "configured provider while recording a separate fallback observation."
        ),
    },
]

OPERATIONAL_METRICS: list[dict[str, object]] = [
    {
        "region": "us-east",
        "service": "checkout-assistant",
        "requests": 14200,
        "errors": 284,
        "p95_latency_ms": 1420.0,
        "total_tokens": 9850000,
        "estimated_cost_usd": 4.92,
    },
    {
        "region": "eu-west",
        "service": "checkout-assistant",
        "requests": 9800,
        "errors": 98,
        "p95_latency_ms": 1180.0,
        "total_tokens": 6420000,
        "estimated_cost_usd": 3.21,
    },
    {
        "region": "us-east",
        "service": "ticket-triage-bot",
        "requests": 22500,
        "errors": 1125,
        "p95_latency_ms": 2650.0,
        "total_tokens": 15200000,
        "estimated_cost_usd": 7.60,
    },
    {
        "region": "ap-south",
        "service": "ticket-triage-bot",
        "requests": 6100,
        "errors": 122,
        "p95_latency_ms": 1890.0,
        "total_tokens": 4100000,
        "estimated_cost_usd": 2.05,
    },
]
