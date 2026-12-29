"""Operational alerting engine evaluating configurable threshold rules."""

from __future__ import annotations

from typing import Any

from backend.analytics import compute_analytics
from backend.storage import Storage


class AlertEngine:
    """Evaluates monitoring rules against recorded traces and telemetry queue."""

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def evaluate_rules(self) -> list[dict[str, Any]]:
        rules = self.storage.list_alert_rules()
        t_stats = self.storage.get_telemetry_stats()
        triggered: list[dict[str, Any]] = []

        for rule in rules:
            if not rule["enabled"]:
                continue
            hours = max(1, int(rule["window_minutes"]) // 60 or 1)
            analytics = compute_analytics(self.storage, hours=hours)

            metric_name = rule["metric"]
            val: float | None = None
            if metric_name == "error_rate" and analytics["total_requests"] > 0:
                val = float(analytics["error_rate"])
            elif metric_name == "p95_latency_ms" and analytics["p95_latency_ms"] is not None:
                val = float(analytics["p95_latency_ms"])
            elif metric_name == "retry_rate" and analytics["total_requests"] > 0:
                val = float(analytics["retry_rate"])
            elif metric_name == "total_tokens":
                val = float(analytics["tokens"]["total_tokens"])
            elif metric_name == "estimated_cost_usd":
                val = float(analytics["estimated_cost_usd"])
            elif metric_name == "failed_deliveries":
                val = float(t_stats["failed_delivery"])

            if val is None:
                continue

            threshold = float(rule["threshold"])
            comp = rule["comparison"]
            breached = (val > threshold) if comp == "gt" else (val < threshold)
            if not breached:
                continue

            # Avoid duplicate active alert for the same rule with identical triggering value
            active = self.storage.list_alerts(status="active", limit=50)
            if any(
                a["rule_id"] == rule["rule_id"] and abs(float(a["triggering_value"]) - val) < 1e-6
                for a in active
            ):
                continue

            alert = self.storage.create_alert(
                {
                    "rule_id": rule["rule_id"],
                    "rule_name": rule["name"],
                    "severity": rule["severity"],
                    "metric": metric_name,
                    "triggering_value": round(val, 6),
                    "threshold": threshold,
                    "message": (
                        f"{rule['name']} breached: {metric_name}={round(val, 4)} "
                        f"({comp} {threshold})"
                    ),
                }
            )
            triggered.append(alert)

        return triggered
