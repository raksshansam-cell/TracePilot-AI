"""Execute the 20-question synthetic benchmark against live Groq and Gemini providers."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app import AppContainer
from backend.config import get_settings


async def main() -> None:
    settings = get_settings()
    container = AppContainer(settings)

    # Ensure external AI consent is enabled in settings for live eval
    privacy = container.telemetry.get_privacy_config()
    if not privacy["external_ai_consent"]:
        print("External AI consent is disabled; skipping live provider evaluation.")
        return

    results_summary = {}
    for prov in ("groq", "gemini"):
        if not container.providers.is_configured(prov):
            results_summary[prov] = {"skipped": True, "reason": f"{prov} API key not configured"}
            continue
        run = await container.evaluations.run_benchmark(
            name=f"Live 20-Task Benchmark ({prov})",
            provider=prov,
            limit=20,
            use_llm_judge=False,
            allow_fallback=True,
        )
        await container.telemetry.process_telemetry_queue(limit=30)

        res_list = run.get("results") or []
        trace_providers: dict[str, int] = {}
        failed_tasks = []
        for r in res_list:
            if r.get("trace_id"):
                tr = container.storage.get_trace_detail(r["trace_id"])
                actual_p = (tr or {}).get("provider") or "unknown"
                trace_providers[actual_p] = trace_providers.get(actual_p, 0) + 1
            if not r.get("passed"):
                failed_tasks.append(
                    {
                        "task_id": r["task_id"],
                        "category": r["category"],
                        "error": r.get("error_message"),
                    }
                )

        results_summary[prov] = {
            "run_id": run["run_id"],
            "requested_provider": prov,
            "requested_model": run["model"],
            "actual_provider_counts": trace_providers,
            "total_tasks": run["total_tasks"],
            "success_rate": run["success_rate"],
            "avg_latency_ms": run["avg_latency_ms"],
            "total_tokens": run["total_tokens"],
            "estimated_cost_usd": run["estimated_cost_usd"],
            "category_pass_rates": (run.get("metrics") or {}).get("category_pass_rates"),
            "failed_tasks": failed_tasks,
        }

    container.telemetry.shutdown()
    print(json.dumps(results_summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
