"""Performance, token, and cost analytics computed strictly from recorded traces."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime
from typing import Any

from backend.storage import Storage


def percentile(values: list[float], pct: float) -> float | None:
    """Compute linear-interpolated percentile on a non-empty list."""
    if not values:
        return None
    sorted_vals = sorted(values)
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(sorted_vals[int(k)], 2)
    d0 = sorted_vals[f] * (c - k)
    d1 = sorted_vals[c] * (k - f)
    return round(d0 + d1, 2)


def compute_analytics(
    storage: Storage,
    *,
    hours: int | None = None,
    provider: str | None = None,
    model: str | None = None,
    workflow: str | None = None,
    session_id: str | None = None,
    status: str | None = None,
    prompt_version: int | None = None,
    include_fault_injection: bool = False,
) -> dict[str, Any]:
    all_matching = storage.list_traces(
        limit=2000,
        offset=0,
        hours=hours,
        provider=provider,
        model=model,
        workflow=workflow,
        session_id=session_id,
        status=status,
        prompt_version=prompt_version,
        include_fault_injection=None,
    )
    fault_injection_count = sum(1 for t in all_matching if t.get("is_fault_injection"))
    traces = (
        all_matching
        if include_fault_injection
        else [t for t in all_matching if not t.get("is_fault_injection")]
    )

    total = len(traces)
    low_sample_size = total < 10
    sample_size_label = (
        f"Low sample size (n={total} < 10) — percentiles are directional only"
        if low_sample_size
        else f"Sample size n={total}"
    )

    if total == 0:
        return {
            "sample_size": 0,
            "low_sample_size": True,
            "sample_size_label": sample_size_label,
            "include_fault_injection": include_fault_injection,
            "fault_injection_count": fault_injection_count,
            "total_requests": 0,
            "successful_requests": 0,
            "failed_requests": 0,
            "workflow_failures": 0,
            "workflow_failure_rate": 0.0,
            "total_provider_attempts": 0,
            "provider_attempt_failures": 0,
            "provider_attempt_failure_rate": 0.0,
            "error_rate": 0.0,
            "retry_rate": 0.0,
            "fallback_rate": 0.0,
            "avg_latency_ms": None,
            "p50_latency_ms": None,
            "p95_latency_ms": None,
            "p99_latency_ms": None,
            "avg_llm_latency_ms": None,
            "p95_llm_latency_ms": None,
            "requests_per_minute": 0.0,
            "tokens": {
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "reasoning_tokens": 0,
                "cached_tokens": 0,
                "known_token_traces": 0,
            },
            "estimated_cost_usd": 0.0,
            "known_cost_traces": 0,
            "by_provider_model": [],
            "by_requested_vs_actual": [],
            "by_workflow": [],
            "timeseries": [],
        }

    successful = sum(1 for t in traces if t["status"] == "success")
    failed = total - successful
    retried = sum(1 for t in traces if (t.get("retry_count") or 0) > 0)
    fallbacks = sum(1 for t in traces if t.get("fallback_used"))

    attempt_stats = storage.get_provider_attempt_stats([t["trace_id"] for t in traces])
    total_attempts = attempt_stats["total_attempts"]
    failed_attempts = attempt_stats["failed_attempts"]

    e2e_latencies = [float(t["duration_ms"]) for t in traces if t.get("duration_ms") is not None]
    llm_latencies = [
        float(t["llm_latency_ms"])
        for t in traces
        if t.get("llm_latency_ms") and t["llm_latency_ms"] > 0
    ]

    timestamps: list[datetime] = []
    for t in traces:
        try:
            timestamps.append(datetime.fromisoformat(t["created_at"]))
        except Exception:
            pass
    if len(timestamps) >= 2:
        span_mins = max(1.0, (max(timestamps) - min(timestamps)).total_seconds() / 60.0)
        rpm = round(total / span_mins, 2)
    else:
        rpm = float(total)

    in_tok = sum(int(t["input_tokens"]) for t in traces if t.get("input_tokens") is not None)
    out_tok = sum(int(t["output_tokens"]) for t in traces if t.get("output_tokens") is not None)
    tot_tok = sum(int(t["total_tokens"]) for t in traces if t.get("total_tokens") is not None)
    reas_tok = sum(
        int(t["reasoning_tokens"]) for t in traces if t.get("reasoning_tokens") is not None
    )
    cach_tok = sum(int(t["cached_tokens"]) for t in traces if t.get("cached_tokens") is not None)
    known_tok_traces = sum(1 for t in traces if t.get("total_tokens") is not None)

    known_costs = [
        float(t["estimated_cost_usd"]) for t in traces if t.get("estimated_cost_usd") is not None
    ]
    total_cost = round(sum(known_costs), 6)

    pm_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    ra_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    wf_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    ts_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for t in traces:
        prov = t.get("provider") or "unknown"
        mod = t.get("model") or "unknown"
        req_prov = t.get("requested_provider") or prov
        pm_groups[(prov, mod)].append(t)
        ra_groups[(req_prov, prov)].append(t)
        wf_groups[t.get("workflow") or "direct"].append(t)
        bucket = (t.get("created_at") or "")[:16]
        if bucket:
            ts_groups[bucket].append(t)

    by_provider_model = []
    for (prov, mod), items in sorted(pm_groups.items()):
        lats = [float(x["duration_ms"]) for x in items if x.get("duration_ms") is not None]
        llm_lats = [float(x["llm_latency_ms"]) for x in items if x.get("llm_latency_ms")]
        costs = [
            float(x["estimated_cost_usd"]) for x in items if x.get("estimated_cost_usd") is not None
        ]
        errs = sum(1 for x in items if x["status"] != "success")
        by_provider_model.append(
            {
                "provider": prov,
                "model": mod,
                "requests": len(items),
                "error_rate": round(errs / len(items), 4),
                "avg_latency_ms": round(sum(lats) / len(lats), 2) if lats else None,
                "p95_latency_ms": percentile(lats, 95),
                "avg_llm_latency_ms": round(sum(llm_lats) / len(llm_lats), 2) if llm_lats else None,
                "input_tokens": sum(
                    int(x["input_tokens"]) for x in items if x.get("input_tokens") is not None
                ),
                "output_tokens": sum(
                    int(x["output_tokens"]) for x in items if x.get("output_tokens") is not None
                ),
                "total_tokens": sum(
                    int(x["total_tokens"]) for x in items if x.get("total_tokens") is not None
                ),
                "estimated_cost_usd": round(sum(costs), 6) if costs else None,
            }
        )

    by_requested_vs_actual = [
        {
            "requested_provider": req_p,
            "actual_provider": act_p,
            "requests": len(items),
            "fallback_count": sum(1 for x in items if x.get("fallback_used")),
        }
        for (req_p, act_p), items in sorted(ra_groups.items())
    ]

    by_workflow = []
    for wf_name, items in sorted(wf_groups.items()):
        lats = [float(x["duration_ms"]) for x in items if x.get("duration_ms") is not None]
        errs = sum(1 for x in items if x["status"] != "success")
        by_workflow.append(
            {
                "workflow": wf_name,
                "requests": len(items),
                "error_rate": round(errs / len(items), 4),
                "avg_latency_ms": round(sum(lats) / len(lats), 2) if lats else None,
                "total_tokens": sum(
                    int(x["total_tokens"]) for x in items if x.get("total_tokens") is not None
                ),
            }
        )

    timeseries = []
    for bucket in sorted(ts_groups.keys())[-30:]:
        items = ts_groups[bucket]
        lats = [float(x["duration_ms"]) for x in items if x.get("duration_ms") is not None]
        errs = sum(1 for x in items if x["status"] != "success")
        timeseries.append(
            {
                "bucket": bucket,
                "requests": len(items),
                "errors": errs,
                "error_rate": round(errs / len(items), 4),
                "avg_latency_ms": round(sum(lats) / len(lats), 2) if lats else None,
                "total_tokens": sum(
                    int(x["total_tokens"]) for x in items if x.get("total_tokens") is not None
                ),
            }
        )

    return {
        "sample_size": total,
        "low_sample_size": low_sample_size,
        "sample_size_label": sample_size_label,
        "include_fault_injection": include_fault_injection,
        "fault_injection_count": fault_injection_count,
        "total_requests": total,
        "successful_requests": successful,
        "failed_requests": failed,
        "workflow_failures": failed,
        "workflow_failure_rate": round(failed / total, 4),
        "total_provider_attempts": total_attempts,
        "provider_attempt_failures": failed_attempts,
        "provider_attempt_failure_rate": round(failed_attempts / total_attempts, 4)
        if total_attempts > 0
        else 0.0,
        "error_rate": round(failed / total, 4),
        "retry_rate": round(retried / total, 4),
        "fallback_rate": round(fallbacks / total, 4),
        "avg_latency_ms": round(sum(e2e_latencies) / len(e2e_latencies), 2)
        if e2e_latencies
        else None,
        "p50_latency_ms": percentile(e2e_latencies, 50),
        "p95_latency_ms": percentile(e2e_latencies, 95),
        "p99_latency_ms": percentile(e2e_latencies, 99),
        "avg_llm_latency_ms": round(sum(llm_latencies) / len(llm_latencies), 2)
        if llm_latencies
        else None,
        "p95_llm_latency_ms": percentile(llm_latencies, 95),
        "requests_per_minute": rpm,
        "tokens": {
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "total_tokens": tot_tok,
            "reasoning_tokens": reas_tok,
            "cached_tokens": cach_tok,
            "known_token_traces": known_tok_traces,
        },
        "estimated_cost_usd": total_cost,
        "known_cost_traces": len(known_costs),
        "by_provider_model": by_provider_model,
        "by_requested_vs_actual": by_requested_vs_actual,
        "by_workflow": by_workflow,
        "timeseries": timeseries,
    }
