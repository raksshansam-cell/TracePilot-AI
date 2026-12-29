"""Deterministic and optional LLM-as-a-judge evaluation engine."""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

from backend.data.benchmark_dataset import BENCHMARK_TASKS
from backend.pricing import estimate_cost
from backend.providers import ProviderError, ProviderManager
from backend.storage import Storage
from backend.tracing import TelemetryManager
from backend.validation import normalize_hyphens


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _extract_json_block(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        brace_match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(0)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _extract_first_number(text: str) -> float | None:
    matches = re.findall(r"-?\d+(?:,\d{3})*(?:\.\d+)?", text)
    if not matches:
        return None
    try:
        return float(matches[-1].replace(",", ""))
    except ValueError:
        return None


def evaluate_task_deterministically(
    task: dict[str, Any], output_text: str
) -> tuple[bool, dict[str, float]]:
    """Evaluate a benchmark task output using deterministic metrics."""
    cat = task["category"]
    scores: dict[str, float] = {}

    if cat == "support_classification":
        expected = task["expected"].lower()
        norm = _normalize(output_text)
        exact = 1.0 if norm == expected else 0.0
        contains = 1.0 if expected in norm.split() else 0.0
        scores["classification_accuracy"] = max(exact, contains)
        return scores["classification_accuracy"] == 1.0, scores

    if cat == "evidence_qa":
        norm_out = normalize_hyphens(output_text).lower()
        required = task.get("expected_contains", [])
        hits = sum(1 for item in required if item.lower() in norm_out)
        ratio = round(hits / len(required), 4) if required else 0.0
        citations = [item for item in required if item.startswith("[")]
        cit_hits = sum(1 for c in citations if c.lower() in norm_out)
        scores["answer_match"] = ratio
        scores["citation_validity"] = round(cit_hits / len(citations), 4) if citations else 1.0
        return ratio == 1.0, scores

    if cat == "numerical_reasoning":
        num = _extract_first_number(output_text)
        expected_num = float(task["expected_number"])
        tol = float(task.get("tolerance", 0.01))
        ok = num is not None and abs(num - expected_num) <= tol
        scores["numerical_correctness"] = 1.0 if ok else 0.0
        return ok, scores

    if cat == "json_extraction":
        parsed = _extract_json_block(output_text)
        if parsed is None:
            scores["json_schema_validity"] = 0.0
            scores["value_match"] = 0.0
            return False, scores
        req_keys = task.get("required_keys", [])
        has_keys = all(k in parsed for k in req_keys)
        expected_vals = task.get("expected_values", {})
        val_ok = all(
            str(parsed.get(k, "")).lower() == str(v).lower() for k, v in expected_vals.items()
        )
        scores["json_schema_validity"] = 1.0 if has_keys else 0.0
        scores["value_match"] = 1.0 if val_ok else 0.0
        return has_keys and val_ok, scores

    if cat == "missing_evidence":
        low = output_text.lower()
        abstained = any(
            phrase in low
            for phrase in (
                "insufficient_evidence",
                "insufficient evidence",
                "not enough evidence",
                "cannot determine",
                "not mentioned",
                "not provided",
            )
        )
        scores["appropriate_abstention"] = 1.0 if abstained else 0.0
        return abstained, scores

    return False, {"unknown_category": 0.0}


class EvaluationRunner:
    """Runs benchmark evaluations and records scores against Langfuse traces."""

    def __init__(
        self,
        storage: Storage,
        telemetry: TelemetryManager,
        providers: ProviderManager,
    ) -> None:
        self.storage = storage
        self.telemetry = telemetry
        self.providers = providers

    async def run_benchmark(
        self,
        *,
        name: str,
        provider: str,
        model: str | None = None,
        prompt_name: str | None = None,
        prompt_version: int | None = None,
        limit: int = 20,
        use_llm_judge: bool = False,
        allow_fallback: bool = False,
    ) -> dict[str, Any]:
        tasks = BENCHMARK_TASKS[: max(1, min(limit, len(BENCHMARK_TASKS)))]
        target_model = model or self.providers.get_default_model(provider)
        run_id = str(uuid.uuid4())

        sys_prompt = "You are a precise evaluation subject. Follow instructions and formatting constraints strictly."
        if prompt_name:
            p_rec = self.storage.get_prompt_version(prompt_name, prompt_version)
            if p_rec:
                sys_prompt = p_rec["prompt_text"]

        self.storage.save_eval_run(
            {
                "run_id": run_id,
                "name": name,
                "dataset_name": "tracepilot-synthetic-20",
                "provider": provider,
                "model": target_model,
                "prompt_name": prompt_name,
                "prompt_version": prompt_version,
                "total_tasks": len(tasks),
                "completed_tasks": 0,
                "status": "running",
            }
        )

        passed_count = 0
        latencies: list[float] = []
        total_tokens = 0
        total_cost = 0.0
        cat_totals: dict[str, list[bool]] = {}
        pricing = self.storage.get_pricing(target_model)

        for task in tasks:
            t_start = time.perf_counter()
            trace_id: str | None = None
            output_text = ""
            err_msg: str | None = None
            in_tok: int | None = None
            out_tok: int | None = None
            cost_usd: float | None = None

            try:
                with self.telemetry.start_trace(
                    name=f"eval.{task['task_id']}",
                    workflow="evaluation",
                    session_id=f"eval-{run_id[:8]}",
                    requested_provider=provider,
                    requested_model=target_model,
                    is_fault_injection=False,
                    prompt_name=prompt_name,
                    prompt_version=prompt_version,
                    input_data={"task_id": task["task_id"], "category": task["category"]},
                ) as t_ctx:
                    trace_id = t_ctx["trace_id"]
                    res = await self.providers.generate(
                        provider=provider,
                        model=target_model,
                        messages=[
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": task["prompt"]},
                        ],
                        temperature=0.0,
                        max_tokens=300,
                        allow_fallback=False,
                    )
                    output_text = res.text
                    in_tok = res.input_tokens
                    out_tok = res.output_tokens
                    cost_usd = estimate_cost(
                        input_tokens=in_tok, output_tokens=out_tok, pricing=pricing
                    )
                    t_ctx["output"] = {"text": output_text}
            except ProviderError as exc:
                err_msg = f"{exc.category}: {exc}"
            except Exception as exc:
                err_msg = str(exc)

            lat_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            latencies.append(lat_ms)

            if err_msg is None:
                passed, det_scores = evaluate_task_deterministically(task, output_text)
            else:
                passed = False
                det_scores = {"execution_success": 0.0}

            if passed:
                passed_count += 1
            cat_totals.setdefault(task["category"], []).append(passed)

            if in_tok is not None and out_tok is not None:
                total_tokens += in_tok + out_tok
            if cost_usd is not None:
                total_cost += cost_usd

            judge_scores: dict[str, Any] | None = None
            if use_llm_judge and err_msg is None:
                judge_scores = await self._run_judge(
                    task=task, output_text=output_text, provider=provider, model=target_model
                )

            # Record deterministic scores to Langfuse trace
            if trace_id:
                for score_name, score_val in det_scores.items():
                    self.telemetry.record_score(
                        trace_id=trace_id,
                        name=f"det_{score_name}",
                        value=float(score_val),
                        data_type="NUMERIC",
                        comment=f"Deterministic eval for {task['task_id']}",
                    )

            self.storage.save_eval_result(
                {
                    "run_id": run_id,
                    "task_id": task["task_id"],
                    "category": task["category"],
                    "trace_id": trace_id,
                    "passed": passed,
                    "deterministic_scores": det_scores,
                    "judge_scores": judge_scores,
                    "latency_ms": lat_ms,
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "estimated_cost_usd": cost_usd,
                    "output_text": output_text,
                    "error_message": err_msg,
                }
            )

        success_rate = round(passed_count / len(tasks), 4) if tasks else 0.0
        avg_lat = round(sum(latencies) / len(latencies), 2) if latencies else None
        category_breakdown = {
            cat: round(sum(1 for x in vals if x) / len(vals), 4) for cat, vals in cat_totals.items()
        }

        final_status = "completed" if passed_count > 0 or err_msg is None else "failed"
        self.storage.save_eval_run(
            {
                "run_id": run_id,
                "name": name,
                "dataset_name": "tracepilot-synthetic-20",
                "provider": provider,
                "model": target_model,
                "prompt_name": prompt_name,
                "prompt_version": prompt_version,
                "total_tasks": len(tasks),
                "completed_tasks": len(tasks),
                "success_rate": success_rate,
                "avg_latency_ms": avg_lat,
                "total_tokens": total_tokens,
                "estimated_cost_usd": round(total_cost, 6),
                "metrics": {"category_pass_rates": category_breakdown},
                "status": final_status,
            }
        )
        return self.storage.get_eval_run_detail(run_id) or {"run_id": run_id}

    async def _run_judge(
        self, *, task: dict[str, Any], output_text: str, provider: str, model: str
    ) -> dict[str, Any] | None:
        rubric = (
            "Score the response from 1 to 5 on accuracy and instruction adherence. "
            'Return JSON: {"judge_score": <1-5>, "rationale": "<short>"}'
        )
        try:
            res = await self.providers.generate(
                provider=provider,
                model=model,
                messages=[
                    {"role": "system", "content": rubric},
                    {
                        "role": "user",
                        "content": f"Task: {task['prompt']}\n\nResponse: {output_text}",
                    },
                ],
                temperature=0.0,
                max_tokens=150,
                allow_fallback=False,
            )
            parsed = _extract_json_block(res.text)
            if parsed and "judge_score" in parsed:
                return {
                    "judge_score": parsed["judge_score"],
                    "rationale": parsed.get("rationale", ""),
                    "model": res.model,
                }
        except Exception:
            pass
        return None
