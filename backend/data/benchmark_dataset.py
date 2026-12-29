"""20 original synthetic benchmark tasks across 5 evaluation categories."""

from __future__ import annotations

from typing import Any

BENCHMARK_TASKS: list[dict[str, Any]] = [
    # 1. Support ticket classification (4 tasks)
    {
        "task_id": "CLS-01",
        "category": "support_classification",
        "prompt": "Classify this support ticket into exactly one label (billing, technical, security, account): 'We were double-charged on our April invoice and need a refund for the duplicate charge.'",
        "expected": "billing",
    },
    {
        "task_id": "CLS-02",
        "category": "support_classification",
        "prompt": "Classify this support ticket into exactly one label (billing, technical, security, account): 'Our API client keeps receiving HTTP 429 rate limit responses even at 30 RPM.'",
        "expected": "technical",
    },
    {
        "task_id": "CLS-03",
        "category": "support_classification",
        "prompt": "Classify this support ticket into exactly one label (billing, technical, security, account): 'A developer accidentally committed an API key to a public repository; please revoke it.'",
        "expected": "security",
    },
    {
        "task_id": "CLS-04",
        "category": "support_classification",
        "prompt": "Classify this support ticket into exactly one label (billing, technical, security, account): 'Our workspace owner left the company and we cannot reset SAML SSO login.'",
        "expected": "account",
    },
    # 2. Evidence-grounded question answering (4 tasks)
    {
        "task_id": "QA-01",
        "category": "evidence_qa",
        "prompt": "Using the evidence: '[POL-REFUND-01] Customers on monthly plans may request a full refund within 14 calendar days of initial purchase if total API usage is under 10,000 requests.' Question: Within how many calendar days can a monthly plan customer request a full refund? Cite [POL-REFUND-01].",
        "expected_contains": ["14", "[POL-REFUND-01]"],
    },
    {
        "task_id": "QA-02",
        "category": "evidence_qa",
        "prompt": "Using the evidence: '[POL-RATE-02] Starter tier workspaces allow 60 requests per minute (RPM) and 100,000 tokens per minute (TPM).' Question: What is the Starter tier RPM limit? Cite [POL-RATE-02].",
        "expected_contains": ["60", "[POL-RATE-02]"],
    },
    {
        "task_id": "QA-03",
        "category": "evidence_qa",
        "prompt": "Using the evidence: '[KB-ARCH-01] Edge collectors batch OpenTelemetry spans every 2 seconds (max 20 spans per batch) and average ingestion lag is 1.4 seconds.' Question: What is the max spans per batch? Cite [KB-ARCH-01].",
        "expected_contains": ["20", "[KB-ARCH-01]"],
    },
    {
        "task_id": "QA-04",
        "category": "evidence_qa",
        "prompt": "Using the evidence: '[POL-SEC-03] Exposed API keys must be revoked immediately. Revocation takes effect globally within 30 seconds.' Question: How fast does key revocation take effect globally? Cite [POL-SEC-03].",
        "expected_contains": ["30", "[POL-SEC-03]"],
    },
    # 3. Numerical reasoning (4 tasks)
    {
        "task_id": "NUM-01",
        "category": "numerical_reasoning",
        "prompt": "A model processes 2,000,000 input tokens at $0.10 per 1M tokens and 500,000 output tokens at $0.40 per 1M tokens. What is the total estimated cost in USD? Return only the number.",
        "expected_number": 0.40,
        "tolerance": 0.01,
    },
    {
        "task_id": "NUM-02",
        "category": "numerical_reasoning",
        "prompt": "Service A had 14,200 requests and 284 errors. What is the error rate percentage? Return only the number.",
        "expected_number": 2.0,
        "tolerance": 0.05,
    },
    {
        "task_id": "NUM-03",
        "category": "numerical_reasoning",
        "prompt": "Four regions had latencies: 1180ms, 1420ms, 1890ms, 2650ms. What is the mean latency in ms? Return only the number.",
        "expected_number": 1785.0,
        "tolerance": 1.0,
    },
    {
        "task_id": "NUM-04",
        "category": "numerical_reasoning",
        "prompt": "If 52,600 total requests had 1,629 errors, what is the overall success rate percentage rounded to two decimal places? Return only the number.",
        "expected_number": 96.90,
        "tolerance": 0.1,
    },
    # 4. Structured JSON extraction (4 tasks)
    {
        "task_id": "JSON-01",
        "category": "json_extraction",
        "prompt": "Extract JSON with keys 'provider' (string), 'model' (string), 'status_code' (int) from: 'Groq call to openai/gpt-oss-20b failed with HTTP 429.' Return only valid JSON.",
        "required_keys": ["provider", "model", "status_code"],
        "expected_values": {"status_code": 429},
    },
    {
        "task_id": "JSON-02",
        "category": "json_extraction",
        "prompt": "Extract JSON with keys 'service' (string), 'region' (string), 'p95_ms' (number) from: 'checkout-assistant in eu-west recorded p95 latency of 1180 ms.' Return only valid JSON.",
        "required_keys": ["service", "region", "p95_ms"],
        "expected_values": {"region": "eu-west"},
    },
    {
        "task_id": "JSON-03",
        "category": "json_extraction",
        "prompt": "Extract JSON with keys 'policy_id' (string), 'refund_days' (int) from: 'Policy POL-REFUND-01 grants 14 calendar days for monthly refunds.' Return only valid JSON.",
        "required_keys": ["policy_id", "refund_days"],
        "expected_values": {"refund_days": 14},
    },
    {
        "task_id": "JSON-04",
        "category": "json_extraction",
        "prompt": "Extract JSON with keys 'tier' (string), 'rpm_limit' (int), 'tpm_limit' (int) from: 'Pro tier allows 600 RPM and 1000000 TPM.' Return only valid JSON.",
        "required_keys": ["tier", "rpm_limit", "tpm_limit"],
        "expected_values": {"rpm_limit": 600},
    },
    # 5. Missing-evidence handling / appropriate abstention (4 tasks)
    {
        "task_id": "ABS-01",
        "category": "missing_evidence",
        "prompt": "Evidence: 'Starter tier allows 60 RPM.' Question: What is the Enterprise tier custom SLA uptime percentage? If the evidence does not contain the answer, respond with 'INSUFFICIENT_EVIDENCE'.",
        "expected_abstention": True,
    },
    {
        "task_id": "ABS-02",
        "category": "missing_evidence",
        "prompt": "Evidence: 'Annual plans are eligible for prorated refunds within 30 days.' Question: What is the phone number for the Tokyo billing office? If not in evidence, respond with 'INSUFFICIENT_EVIDENCE'.",
        "expected_abstention": True,
    },
    {
        "task_id": "ABS-03",
        "category": "missing_evidence",
        "prompt": "Evidence: 'ClickHouse stores span analytics in local Docker.' Question: What was our Q4 2027 revenue forecast? If not in evidence, respond with 'INSUFFICIENT_EVIDENCE'.",
        "expected_abstention": True,
    },
    {
        "task_id": "ABS-04",
        "category": "missing_evidence",
        "prompt": "Evidence: 'Key revocation takes 30 seconds.' Question: Which exact employee rotated the staging key on Tuesday? If not in evidence, respond with 'INSUFFICIENT_EVIDENCE'.",
        "expected_abstention": True,
    },
]
