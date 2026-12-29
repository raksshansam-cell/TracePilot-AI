"""Instrumented LangGraph StateGraph workflows for TracePilot AI."""

from __future__ import annotations

import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from backend.data.synthetic_kb import (
    KNOWLEDGE_BASE_DOCS,
    OPERATIONAL_METRICS,
    SUPPORT_POLICIES,
)
from backend.providers import ProviderError, ProviderManager
from backend.tracing import TelemetryManager
from backend.validation import (
    assess_refund_ticket,
    validate_research_response,
    validate_support_response,
)


def _tokenize_query(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def _score_doc(query_tokens: set[str], doc_text: str) -> int:
    doc_tokens = _tokenize_query(doc_text)
    return len(query_tokens & doc_tokens)


class SupportState(TypedDict, total=False):
    query: str
    provider: str
    model: str | None
    allow_fallback: bool
    simulate_failure: bool
    prompt_text: str | None
    category: str
    retrieved_policies: list[dict[str, str]]
    response_text: str
    validation: dict[str, Any]
    regenerated: bool
    status: str
    error_message: str | None
    final_provider: str | None
    final_model: str | None


class ResearchState(TypedDict, total=False):
    query: str
    provider: str
    model: str | None
    allow_fallback: bool
    simulate_failure: bool
    prompt_text: str | None
    query_analysis: dict[str, Any]
    retrieved_docs: list[dict[str, str]]
    answer_text: str
    coverage_eval: dict[str, Any]
    regenerated: bool
    status: str
    error_message: str | None
    final_provider: str | None
    final_model: str | None


class OpsState(TypedDict, total=False):
    query: str
    provider: str
    model: str | None
    allow_fallback: bool
    simulate_failure: bool
    prompt_text: str | None
    ops_records: list[dict[str, Any]]
    computed_stats: dict[str, Any]
    summary_text: str
    numeric_validation: dict[str, Any]
    regenerated: bool
    status: str
    error_message: str | None
    final_provider: str | None
    final_model: str | None


class WorkflowRunner:
    """Runs bounded, observable LangGraph workflows."""

    def __init__(self, telemetry: TelemetryManager, providers: ProviderManager) -> None:
        self.telemetry = telemetry
        self.providers = providers

    async def run_support_agent(
        self,
        *,
        query: str,
        provider: str,
        model: str | None = None,
        allow_fallback: bool = True,
        simulate_failure: bool = False,
        prompt_text: str | None = None,
    ) -> dict[str, Any]:
        telemetry = self.telemetry
        providers = self.providers

        async def classify_ticket(state: SupportState) -> SupportState:
            with telemetry.start_observation(
                name="support.classify_ticket",
                obs_type="span",
                input_data={"query": state["query"]},
            ) as obs:
                q = state["query"].lower()
                if any(k in q for k in ("refund", "invoice", "billing", "charge", "plan")):
                    category = "billing"
                elif any(k in q for k in ("key", "secret", "revoke", "security", "leak")):
                    category = "security"
                elif any(k in q for k in ("sso", "login", "locked", "access", "account")):
                    category = "account"
                else:
                    category = "technical"
                obs["output"] = {"category": category}
                return {"category": category}

        async def retrieve_policies(state: SupportState) -> SupportState:
            with telemetry.start_observation(
                name="support.retrieve_policies",
                obs_type="retriever",
                input_data={"query": state["query"], "category": state.get("category")},
            ) as obs:
                q_tokens = _tokenize_query(state["query"])
                scored = sorted(
                    SUPPORT_POLICIES,
                    key=lambda p: (
                        (2 if p["category"] == state.get("category") else 0)
                        + _score_doc(q_tokens, f"{p['title']} {p['content']}")
                    ),
                    reverse=True,
                )
                top = scored[:2]
                obs["output"] = {"policy_ids": [p["id"] for p in top]}
                return {"retrieved_policies": top}

        async def generate_response(state: SupportState) -> SupportState:
            with telemetry.start_observation(
                name="support.generate_response",
                obs_type="agent",
                input_data={
                    "category": state.get("category"),
                    "policies": [p["id"] for p in state.get("retrieved_policies", [])],
                },
            ) as obs:
                policies_ctx = "\n".join(
                    f"[{p['id']}] {p['title']}: {p['content']}"
                    for p in state.get("retrieved_policies", [])
                )
                sys_prompt = state.get("prompt_text") or (
                    "You are a factual customer support agent. Answer strictly using the provided "
                    "support policies and cite policy IDs with ASCII hyphens like [POL-REFUND-01]. "
                    "For refunds: distinguish initial purchase date from recurring billing/renewal dates, "
                    "do NOT assume duplicate-charge refund eligibility (not covered by POL-REFUND-01), "
                    "and request clarification if plan type, initial purchase date, or API usage is missing "
                    "or contradictory."
                )
                assessment = (
                    assess_refund_ticket(state["query"])
                    if any(p["id"] == "POL-REFUND-01" for p in state.get("retrieved_policies", []))
                    else None
                )
                messages = [
                    {"role": "system", "content": sys_prompt},
                    {
                        "role": "user",
                        "content": (
                            f"Category: {state.get('category')}\n\n"
                            f"Policies:\n{policies_ctx}\n\n"
                            f"Deterministic Ticket Facts: {assessment}\n\n"
                            f"Ticket: {state['query']}"
                        ),
                    },
                ]
                try:
                    res = await providers.generate(
                        provider=state["provider"],
                        model=state.get("model"),
                        messages=messages,
                        allow_fallback=bool(state.get("allow_fallback", True)),
                        simulate_failure=bool(state.get("simulate_failure", False)),
                    )
                    obs["output"] = {"provider": res.provider, "model": res.model, "text": res.text}
                    return {
                        "response_text": res.text,
                        "status": "success",
                        "error_message": None,
                        "final_provider": res.provider,
                        "final_model": res.model,
                    }
                except ProviderError as exc:
                    obs["status"] = "error"
                    obs["level"] = "ERROR"
                    obs["status_message"] = str(exc)
                    return {
                        "response_text": "",
                        "status": "partial_failure",
                        "error_message": f"{exc.category}: {exc}",
                        "final_provider": state["provider"],
                        "final_model": state.get("model"),
                    }

        async def validate_evidence(state: SupportState) -> SupportState:
            with telemetry.start_observation(
                name="support.validate_evidence",
                obs_type="evaluator",
                input_data={"has_response": bool(state.get("response_text"))},
            ) as obs:
                resp = state.get("response_text") or ""
                policies = state.get("retrieved_policies", [])
                val = validate_support_response(
                    query=state["query"],
                    response_text=resp,
                    retrieved_policies=policies,
                )
                regenerated = False

                if resp and val["grounding_status"] != "supported" and not state.get("regenerated"):
                    with telemetry.start_observation(
                        name="support.regenerate_response",
                        obs_type="agent",
                        input_data={"reasons": val["factual_grounding"]["reasons"]},
                    ) as regen_obs:
                        policies_ctx = "\n".join(
                            f"[{p['id']}] {p['title']}: {p['content']}" for p in policies
                        )
                        feedback = "; ".join(val["factual_grounding"]["reasons"])
                        regen_messages = [
                            {
                                "role": "system",
                                "content": (
                                    "Revise your previous answer to fix all evidence validation errors. "
                                    "Cite exact policy IDs with ASCII hyphens (e.g. [POL-REFUND-01]), "
                                    "respect the deterministic eligibility assessment, never assume "
                                    "duplicate-charge refund eligibility, and ask for clarification if needed."
                                ),
                            },
                            {
                                "role": "user",
                                "content": (
                                    f"Policies:\n{policies_ctx}\n\n"
                                    f"Deterministic Assessment: {val.get('eligibility_assessment')}\n\n"
                                    f"Previous Draft: {resp}\n\n"
                                    f"Validation Errors: {feedback}\n\n"
                                    f"Original Ticket: {state['query']}"
                                ),
                            },
                        ]
                        try:
                            res = await providers.generate(
                                provider=state["provider"],
                                model=state.get("model"),
                                messages=regen_messages,
                                allow_fallback=bool(state.get("allow_fallback", True)),
                                simulate_failure=False,
                            )
                            resp = res.text
                            regenerated = True
                            regen_obs["output"] = {
                                "provider": res.provider,
                                "model": res.model,
                                "text": resp,
                            }
                            val = validate_support_response(
                                query=state["query"],
                                response_text=resp,
                                retrieved_policies=policies,
                            )
                        except ProviderError as exc:
                            regen_obs["status"] = "error"
                            regen_obs["level"] = "ERROR"
                            regen_obs["status_message"] = str(exc)

                val["regenerated"] = regenerated
                obs["output"] = val
                return {"response_text": resp, "validation": val, "regenerated": regenerated}

        graph = StateGraph(SupportState)
        graph.add_node("classify", classify_ticket)
        graph.add_node("retrieve", retrieve_policies)
        graph.add_node("generate", generate_response)
        graph.add_node("validate", validate_evidence)
        graph.add_edge(START, "classify")
        graph.add_edge("classify", "retrieve")
        graph.add_edge("retrieve", "generate")
        graph.add_edge("generate", "validate")
        graph.add_edge("validate", END)

        compiled = graph.compile()
        result = await compiled.ainvoke(
            {
                "query": query,
                "provider": provider,
                "model": model,
                "allow_fallback": allow_fallback,
                "simulate_failure": simulate_failure,
                "prompt_text": prompt_text,
            }
        )
        return dict(result)

    async def run_research_agent(
        self,
        *,
        query: str,
        provider: str,
        model: str | None = None,
        allow_fallback: bool = True,
        simulate_failure: bool = False,
        prompt_text: str | None = None,
    ) -> dict[str, Any]:
        telemetry = self.telemetry
        providers = self.providers

        async def analyze_question(state: ResearchState) -> ResearchState:
            with telemetry.start_observation(
                name="research.analyze_question",
                obs_type="span",
                input_data={"query": state["query"]},
            ) as obs:
                tokens = sorted(_tokenize_query(state["query"]))
                analysis = {"keywords": tokens[:10], "word_count": len(state["query"].split())}
                obs["output"] = analysis
                return {"query_analysis": analysis}

        async def retrieve_docs(state: ResearchState) -> ResearchState:
            with telemetry.start_observation(
                name="research.retrieve_docs",
                obs_type="retriever",
                input_data={"keywords": state.get("query_analysis", {}).get("keywords", [])},
            ) as obs:
                q_tokens = _tokenize_query(state["query"])
                ranked = sorted(
                    KNOWLEDGE_BASE_DOCS,
                    key=lambda d: _score_doc(q_tokens, f"{d['title']} {d['content']}"),
                    reverse=True,
                )
                top = [
                    d for d in ranked if _score_doc(q_tokens, f"{d['title']} {d['content']}") > 0
                ][:2]
                if not top:
                    top = ranked[:1]
                obs["output"] = {"doc_ids": [d["id"] for d in top]}
                return {"retrieved_docs": top}

        async def generate_answer(state: ResearchState) -> ResearchState:
            with telemetry.start_observation(
                name="research.generate_answer",
                obs_type="agent",
                input_data={"doc_ids": [d["id"] for d in state.get("retrieved_docs", [])]},
            ) as obs:
                docs_ctx = "\n".join(
                    f"[{d['id']}] {d['title']}: {d['content']}"
                    for d in state.get("retrieved_docs", [])
                )
                sys_prompt = state.get("prompt_text") or (
                    "You are a technical research assistant. Answer the question using only the "
                    "provided knowledge base documents and include inline citations such as [KB-ARCH-01]."
                )
                messages = [
                    {"role": "system", "content": sys_prompt},
                    {
                        "role": "user",
                        "content": f"Documents:\n{docs_ctx}\n\nQuestion: {state['query']}",
                    },
                ]
                try:
                    res = await providers.generate(
                        provider=state["provider"],
                        model=state.get("model"),
                        messages=messages,
                        allow_fallback=bool(state.get("allow_fallback", True)),
                        simulate_failure=bool(state.get("simulate_failure", False)),
                    )
                    obs["output"] = {"provider": res.provider, "model": res.model, "text": res.text}
                    return {
                        "answer_text": res.text,
                        "status": "success",
                        "error_message": None,
                        "final_provider": res.provider,
                        "final_model": res.model,
                    }
                except ProviderError as exc:
                    obs["status"] = "error"
                    obs["level"] = "ERROR"
                    obs["status_message"] = str(exc)
                    return {
                        "answer_text": "",
                        "status": "partial_failure",
                        "error_message": f"{exc.category}: {exc}",
                        "final_provider": state["provider"],
                        "final_model": state.get("model"),
                    }

        async def evaluate_coverage(state: ResearchState) -> ResearchState:
            with telemetry.start_observation(
                name="research.evaluate_coverage",
                obs_type="evaluator",
                input_data={"has_answer": bool(state.get("answer_text"))},
            ) as obs:
                ans = state.get("answer_text") or ""
                docs = state.get("retrieved_docs", [])
                ev = validate_research_response(response_text=ans, retrieved_docs=docs)
                regenerated = False

                if ans and ev["grounding_status"] != "supported" and not state.get("regenerated"):
                    with telemetry.start_observation(
                        name="research.regenerate_answer",
                        obs_type="agent",
                        input_data={"reasons": ev["reasons"]},
                    ) as regen_obs:
                        docs_ctx = "\n".join(
                            f"[{d['id']}] {d['title']}: {d['content']}" for d in docs
                        )
                        regen_messages = [
                            {
                                "role": "system",
                                "content": (
                                    "Revise your answer so it cites all relevant retrieved documents "
                                    "using exact bracketed IDs with ASCII hyphens (e.g. [KB-ARCH-01])."
                                ),
                            },
                            {
                                "role": "user",
                                "content": (
                                    f"Documents:\n{docs_ctx}\n\n"
                                    f"Previous Answer: {ans}\n\n"
                                    f"Issues: {ev['reasons']}\n\nQuestion: {state['query']}"
                                ),
                            },
                        ]
                        try:
                            res = await providers.generate(
                                provider=state["provider"],
                                model=state.get("model"),
                                messages=regen_messages,
                                allow_fallback=bool(state.get("allow_fallback", True)),
                                simulate_failure=False,
                            )
                            ans = res.text
                            regenerated = True
                            regen_obs["output"] = {
                                "provider": res.provider,
                                "model": res.model,
                                "text": ans,
                            }
                            ev = validate_research_response(response_text=ans, retrieved_docs=docs)
                        except ProviderError as exc:
                            regen_obs["status"] = "error"
                            regen_obs["level"] = "ERROR"
                            regen_obs["status_message"] = str(exc)

                ev["regenerated"] = regenerated
                obs["output"] = ev
                return {"answer_text": ans, "coverage_eval": ev, "regenerated": regenerated}

        graph = StateGraph(ResearchState)
        graph.add_node("analyze", analyze_question)
        graph.add_node("retrieve", retrieve_docs)
        graph.add_node("generate", generate_answer)
        graph.add_node("evaluate", evaluate_coverage)
        graph.add_edge(START, "analyze")
        graph.add_edge("analyze", "retrieve")
        graph.add_edge("retrieve", "generate")
        graph.add_edge("generate", "evaluate")
        graph.add_edge("evaluate", END)

        compiled = graph.compile()
        result = await compiled.ainvoke(
            {
                "query": query,
                "provider": provider,
                "model": model,
                "allow_fallback": allow_fallback,
                "simulate_failure": simulate_failure,
                "prompt_text": prompt_text,
            }
        )
        return dict(result)

    async def run_ops_analysis_agent(
        self,
        *,
        query: str,
        provider: str,
        model: str | None = None,
        allow_fallback: bool = True,
        simulate_failure: bool = False,
        prompt_text: str | None = None,
    ) -> dict[str, Any]:
        telemetry = self.telemetry
        providers = self.providers

        async def retrieve_ops_data(state: OpsState) -> OpsState:
            with telemetry.start_observation(
                name="ops.retrieve_data",
                obs_type="retriever",
                input_data={"query": state["query"]},
            ) as obs:
                obs["output"] = {"record_count": len(OPERATIONAL_METRICS)}
                return {"ops_records": list(OPERATIONAL_METRICS)}

        async def run_calculator_tool(state: OpsState) -> OpsState:
            with telemetry.start_observation(
                name="ops.calculator_tool",
                obs_type="tool",
                input_data={"records": len(state.get("ops_records", []))},
            ) as obs:
                records = state.get("ops_records", [])
                total_requests = sum(int(r["requests"]) for r in records)
                total_errors = sum(int(r["errors"]) for r in records)
                total_tokens = sum(int(r["total_tokens"]) for r in records)
                total_cost = round(sum(float(r["estimated_cost_usd"]) for r in records), 2)
                error_rate_pct = (
                    round((total_errors / total_requests) * 100.0, 2) if total_requests else 0.0
                )
                worst_service = max(records, key=lambda r: float(r["p95_latency_ms"]))
                stats = {
                    "total_requests": total_requests,
                    "total_errors": total_errors,
                    "error_rate_pct": error_rate_pct,
                    "total_tokens": total_tokens,
                    "total_estimated_cost_usd": total_cost,
                    "highest_p95_service": worst_service["service"],
                    "highest_p95_region": worst_service["region"],
                    "highest_p95_ms": worst_service["p95_latency_ms"],
                }
                obs["output"] = stats
                return {"computed_stats": stats}

        async def generate_summary(state: OpsState) -> OpsState:
            with telemetry.start_observation(
                name="ops.generate_summary",
                obs_type="agent",
                input_data={"computed_stats": state.get("computed_stats")},
            ) as obs:
                stats = state.get("computed_stats", {})
                sys_prompt = state.get("prompt_text") or (
                    "You are an operations analyst. Produce a concise executive summary using the exact "
                    "calculated operational metrics provided. Include total_requests, error_rate_pct, "
                    "and total_estimated_cost_usd."
                )
                messages = [
                    {"role": "system", "content": sys_prompt},
                    {
                        "role": "user",
                        "content": f"Computed Metrics:\n{stats}\n\nFocus: {state['query']}",
                    },
                ]
                try:
                    res = await providers.generate(
                        provider=state["provider"],
                        model=state.get("model"),
                        messages=messages,
                        allow_fallback=bool(state.get("allow_fallback", True)),
                        simulate_failure=bool(state.get("simulate_failure", False)),
                    )
                    obs["output"] = {"provider": res.provider, "model": res.model, "text": res.text}
                    return {
                        "summary_text": res.text,
                        "status": "success",
                        "error_message": None,
                        "final_provider": res.provider,
                        "final_model": res.model,
                    }
                except ProviderError as exc:
                    obs["status"] = "error"
                    obs["level"] = "ERROR"
                    obs["status_message"] = str(exc)
                    return {
                        "summary_text": "",
                        "status": "partial_failure",
                        "error_message": f"{exc.category}: {exc}",
                        "final_provider": state["provider"],
                        "final_model": state.get("model"),
                    }

        async def validate_numbers(state: OpsState) -> OpsState:
            with telemetry.start_observation(
                name="ops.validate_numbers",
                obs_type="evaluator",
                input_data={"has_summary": bool(state.get("summary_text"))},
            ) as obs:
                summary = state.get("summary_text") or ""
                stats = state.get("computed_stats", {})
                checks = {
                    "mentions_total_requests": str(stats.get("total_requests"))
                    in summary.replace(",", ""),
                    "mentions_error_rate": str(stats.get("error_rate_pct")) in summary,
                    "mentions_cost": str(stats.get("total_estimated_cost_usd")) in summary,
                }
                val = {
                    "checks": checks,
                    "all_numeric_checks_passed": bool(summary) and all(checks.values()),
                }
                obs["output"] = val
                return {"numeric_validation": val}

        graph = StateGraph(OpsState)
        graph.add_node("retrieve", retrieve_ops_data)
        graph.add_node("calculate", run_calculator_tool)
        graph.add_node("summarize", generate_summary)
        graph.add_node("validate", validate_numbers)
        graph.add_edge(START, "retrieve")
        graph.add_edge("retrieve", "calculate")
        graph.add_edge("calculate", "summarize")
        graph.add_edge("summarize", "validate")
        graph.add_edge("validate", END)

        compiled = graph.compile()
        result = await compiled.ainvoke(
            {
                "query": query,
                "provider": provider,
                "model": model,
                "allow_fallback": allow_fallback,
                "simulate_failure": simulate_failure,
                "prompt_text": prompt_text,
            }
        )
        return dict(result)
