"""FastAPI backend for TracePilot AI."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.alerts import AlertEngine
from backend.analytics import compute_analytics
from backend.config import Settings, get_settings
from backend.data.benchmark_dataset import BENCHMARK_TASKS
from backend.evaluations import EvaluationRunner
from backend.pricing import ModelPricing
from backend.prompts import PromptManager
from backend.providers import ProviderManager
from backend.security import sanitize_error_message
from backend.storage import Storage
from backend.tracing import TelemetryManager
from backend.workflows import WorkflowRunner


# --- Pydantic Request Schemas ---
class RunWorkflowRequest(BaseModel):
    workflow: str = Field(pattern="^(support_agent|research_agent|ops_analysis_agent)$")
    query: str = Field(min_length=1, max_length=4000)
    provider: str = Field(default="groq", pattern="^(groq|gemini)$")
    model: str | None = None
    session_id: str | None = None
    user_id: str | None = "anon-user"
    prompt_name: str | None = None
    prompt_version: int | None = None
    allow_fallback: bool = True
    simulate_failure: bool = False


class PricingUpsertRequest(BaseModel):
    model_id: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    input_price_per_1m: float = Field(ge=0.0)
    output_price_per_1m: float = Field(ge=0.0)
    currency: str = "USD"
    pricing_date: str = "2026-12-29"
    pricing_source: str = "Illustrative estimate (unverified)"
    pricing_verified: bool = False


class CreatePromptRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    prompt_text: str = Field(min_length=1, max_length=16000)
    config: dict[str, Any] | None = None
    labels: list[str] = Field(default_factory=list)
    commit_message: str | None = None


class RunEvaluationRequest(BaseModel):
    name: str = Field(default="Benchmark Run", min_length=1)
    provider: str = Field(default="groq", pattern="^(groq|gemini)$")
    model: str | None = None
    prompt_name: str | None = None
    prompt_version: int | None = None
    limit: int = Field(default=20, ge=1, le=20)
    use_llm_judge: bool = False


class CompareProvidersRequest(BaseModel):
    name: str = Field(default="Groq vs Gemini Comparison")
    prompt_name: str | None = None
    prompt_version: int | None = None
    limit: int = Field(default=10, ge=1, le=20)
    use_llm_judge: bool = False


class ComparePromptsRequest(BaseModel):
    prompt_name: str
    version_a: int
    version_b: int
    provider: str = Field(default="groq", pattern="^(groq|gemini)$")
    limit: int = Field(default=5, ge=1, le=20)


class AlertRuleUpsertRequest(BaseModel):
    rule_id: str
    name: str
    metric: str
    threshold: float
    comparison: str = Field(default="gt", pattern="^(gt|lt)$")
    severity: str = Field(default="warning", pattern="^(info|warning|critical)$")
    enabled: bool = True
    window_minutes: int = Field(default=60, ge=1, le=1440)


class PrivacySettingsRequest(BaseModel):
    external_ai_consent: bool
    external_langfuse_consent: bool
    metadata_only_tracing: bool


class AppContainer:
    """Holds initialized service singletons for FastAPI app state."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.storage = Storage(settings.resolved_db_path)
        self.telemetry = TelemetryManager(settings, self.storage)
        self.providers = ProviderManager(settings, self.telemetry)
        self.workflows = WorkflowRunner(self.telemetry, self.providers)
        self.prompts = PromptManager(self.storage, self.telemetry)
        self.evaluations = EvaluationRunner(self.storage, self.telemetry, self.providers)
        self.alerts = AlertEngine(self.storage)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    container = AppContainer(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.container = container

        async def _queue_loop() -> None:
            while True:
                try:
                    await container.telemetry.process_telemetry_queue(limit=20)
                    container.alerts.evaluate_rules()
                except Exception:
                    pass
                await asyncio.sleep(10)

        bg_task = asyncio.create_task(_queue_loop())
        try:
            yield
        finally:
            bg_task.cancel()
            try:
                await bg_task
            except asyncio.CancelledError:
                pass
            container.telemetry.shutdown()

    app = FastAPI(
        title="TracePilot AI",
        description="LLM Observability, Evaluation & Performance Monitoring System",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def c() -> AppContainer:
        return app.state.container

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        lf = c().telemetry.check_langfuse_health()
        return {
            "status": "ok",
            "langfuse": lf,
            "telemetry_queue": c().storage.get_telemetry_stats(),
        }

    # --- Workflows ---
    @app.post("/api/workflows/run")
    async def run_workflow(req: RunWorkflowRequest) -> dict[str, Any]:
        prompt_text: str | None = None
        if req.prompt_name:
            p_rec = c().prompts.get_prompt(req.prompt_name, req.prompt_version)
            if p_rec:
                prompt_text = p_rec["prompt_text"]

        with c().telemetry.start_trace(
            name=f"workflow.{req.workflow}",
            workflow=req.workflow,
            session_id=req.session_id,
            user_id=req.user_id,
            prompt_name=req.prompt_name,
            prompt_version=req.prompt_version,
            requested_provider=req.provider,
            requested_model=req.model or c().providers.get_default_model(req.provider),
            is_fault_injection=req.simulate_failure,
            input_data={"query": req.query, "provider": req.provider, "model": req.model},
        ) as t_ctx:
            if req.workflow == "support_agent":
                result = await c().workflows.run_support_agent(
                    query=req.query,
                    provider=req.provider,
                    model=req.model,
                    allow_fallback=req.allow_fallback,
                    simulate_failure=req.simulate_failure,
                    prompt_text=prompt_text,
                )
            elif req.workflow == "research_agent":
                result = await c().workflows.run_research_agent(
                    query=req.query,
                    provider=req.provider,
                    model=req.model,
                    allow_fallback=req.allow_fallback,
                    simulate_failure=req.simulate_failure,
                    prompt_text=prompt_text,
                )
            else:
                result = await c().workflows.run_ops_analysis_agent(
                    query=req.query,
                    provider=req.provider,
                    model=req.model,
                    allow_fallback=req.allow_fallback,
                    simulate_failure=req.simulate_failure,
                    prompt_text=prompt_text,
                )

            if result.get("status") != "success":
                t_ctx["status"] = "error"
                t_ctx["error_message"] = result.get("error_message")
            t_ctx["output"] = result
            trace_id = t_ctx["trace_id"]

        # Trigger immediate queue verification & alert evaluation
        await c().telemetry.process_telemetry_queue(limit=5)
        c().alerts.evaluate_rules()
        trace_detail = c().storage.get_trace_detail(trace_id)
        return {"trace": trace_detail, "result": result}

    # --- Traces ---
    @app.get("/api/traces")
    async def list_traces(
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        provider: str | None = None,
        model: str | None = None,
        workflow: str | None = None,
        session_id: str | None = None,
        status: str | None = None,
        prompt_version: int | None = None,
        hours: int | None = None,
        search: str | None = None,
        include_fault_injection: bool | None = None,
    ) -> dict[str, Any]:
        items = c().storage.list_traces(
            limit=limit,
            offset=offset,
            provider=provider,
            model=model,
            workflow=workflow,
            session_id=session_id,
            status=status,
            prompt_version=prompt_version,
            hours=hours,
            search=search,
            include_fault_injection=include_fault_injection,
        )
        return {"traces": items, "count": len(items)}

    @app.get("/api/traces/{trace_id}")
    async def get_trace(trace_id: str) -> dict[str, Any]:
        detail = c().storage.get_trace_detail(trace_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Trace not found")
        return detail

    @app.post("/api/traces/{trace_id}/verify")
    async def verify_trace(trace_id: str) -> dict[str, Any]:
        detail = c().storage.get_trace_detail(trace_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Trace not found")
        lf_id = detail.get("langfuse_trace_id") or trace_id
        c().telemetry.flush()
        ok, err = await asyncio.to_thread(c().telemetry.verify_trace_in_langfuse, lf_id)
        if ok:
            lf_url = (
                c().telemetry.client.get_trace_url(trace_id=lf_id) if c().telemetry.client else None
            )
            c().storage.update_trace_delivery_status(
                trace_id, "confirmed_in_langfuse", langfuse_url=lf_url
            )
            return {
                "verified": True,
                "delivery_status": "confirmed_in_langfuse",
                "langfuse_url": lf_url,
            }
        return {"verified": False, "delivery_status": detail.get("delivery_status"), "detail": err}

    # --- Analytics & Pricing ---
    @app.get("/api/analytics")
    async def get_analytics(
        hours: int | None = None,
        provider: str | None = None,
        model: str | None = None,
        workflow: str | None = None,
        session_id: str | None = None,
        status: str | None = None,
        prompt_version: int | None = None,
        include_fault_injection: bool = False,
    ) -> dict[str, Any]:
        return compute_analytics(
            c().storage,
            hours=hours,
            provider=provider,
            model=model,
            workflow=workflow,
            session_id=session_id,
            status=status,
            prompt_version=prompt_version,
            include_fault_injection=include_fault_injection,
        )

    @app.get("/api/pricing")
    async def list_pricing() -> dict[str, Any]:
        items = [
            {
                "model_id": p.model_id,
                "provider": p.provider,
                "input_price_per_1m": p.input_price_per_1m,
                "output_price_per_1m": p.output_price_per_1m,
                "currency": p.currency,
                "pricing_date": p.pricing_date,
                "pricing_source": p.pricing_source,
                "pricing_verified": p.pricing_verified,
            }
            for p in c().storage.list_pricing()
        ]
        return {"pricing": items}

    @app.post("/api/pricing")
    async def upsert_pricing(req: PricingUpsertRequest) -> dict[str, Any]:
        entry = ModelPricing(
            model_id=req.model_id,
            provider=req.provider,
            input_price_per_1m=req.input_price_per_1m,
            output_price_per_1m=req.output_price_per_1m,
            currency=req.currency,
            pricing_date=req.pricing_date,
            pricing_source=req.pricing_source,
            pricing_verified=req.pricing_verified,
        )
        c().storage.upsert_pricing(entry)
        return {"status": "saved", "model_id": req.model_id}

    # --- Prompts ---
    @app.get("/api/prompts")
    async def list_prompts(name: str | None = None) -> dict[str, Any]:
        return {"prompts": c().prompts.list_prompts(name=name)}

    @app.post("/api/prompts")
    async def create_prompt(req: CreatePromptRequest) -> dict[str, Any]:
        created = c().prompts.create_prompt(
            name=req.name,
            prompt_text=req.prompt_text,
            config=req.config,
            labels=req.labels,
            commit_message=req.commit_message,
        )
        return created

    @app.get("/api/prompts/{name}/compare")
    async def compare_prompt_versions(name: str, version_a: int, version_b: int) -> dict[str, Any]:
        diff = c().prompts.compare_versions(name, version_a, version_b)
        if diff is None:
            raise HTTPException(status_code=404, detail="One or both prompt versions not found")
        return diff

    @app.post("/api/prompts/compare-run")
    async def run_prompt_comparison(req: ComparePromptsRequest) -> dict[str, Any]:
        run_a = await c().evaluations.run_benchmark(
            name=f"Prompt {req.prompt_name} v{req.version_a}",
            provider=req.provider,
            prompt_name=req.prompt_name,
            prompt_version=req.version_a,
            limit=req.limit,
        )
        run_b = await c().evaluations.run_benchmark(
            name=f"Prompt {req.prompt_name} v{req.version_b}",
            provider=req.provider,
            prompt_name=req.prompt_name,
            prompt_version=req.version_b,
            limit=req.limit,
        )
        return {"run_a": run_a, "run_b": run_b}

    # --- Evaluations ---
    @app.get("/api/evaluations/dataset")
    async def get_benchmark_dataset() -> dict[str, Any]:
        return {
            "dataset_name": "tracepilot-synthetic-20",
            "count": len(BENCHMARK_TASKS),
            "tasks": BENCHMARK_TASKS,
        }

    @app.get("/api/evaluations/runs")
    async def list_eval_runs() -> dict[str, Any]:
        return {"runs": c().storage.list_eval_runs()}

    @app.get("/api/evaluations/runs/{run_id}")
    async def get_eval_run(run_id: str) -> dict[str, Any]:
        detail = c().storage.get_eval_run_detail(run_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Evaluation run not found")
        return detail

    @app.post("/api/evaluations/run")
    async def run_evaluation(req: RunEvaluationRequest) -> dict[str, Any]:
        detail = await c().evaluations.run_benchmark(
            name=req.name,
            provider=req.provider,
            model=req.model,
            prompt_name=req.prompt_name,
            prompt_version=req.prompt_version,
            limit=req.limit,
            use_llm_judge=req.use_llm_judge,
        )
        await c().telemetry.process_telemetry_queue(limit=20)
        return detail

    @app.post("/api/evaluations/compare-providers")
    async def compare_providers(req: CompareProvidersRequest) -> dict[str, Any]:
        groq_run = await c().evaluations.run_benchmark(
            name=f"{req.name} (Groq)",
            provider="groq",
            prompt_name=req.prompt_name,
            prompt_version=req.prompt_version,
            limit=req.limit,
            use_llm_judge=req.use_llm_judge,
        )
        gemini_run = await c().evaluations.run_benchmark(
            name=f"{req.name} (Gemini)",
            provider="gemini",
            prompt_name=req.prompt_name,
            prompt_version=req.prompt_version,
            limit=req.limit,
            use_llm_judge=req.use_llm_judge,
        )
        await c().telemetry.process_telemetry_queue(limit=20)
        return {"groq": groq_run, "gemini": gemini_run}

    # --- Alerts ---
    @app.get("/api/alerts")
    async def list_alerts(status: str | None = None) -> dict[str, Any]:
        return {
            "alerts": c().storage.list_alerts(status=status),
            "rules": c().storage.list_alert_rules(),
        }

    @app.post("/api/alerts/evaluate")
    async def evaluate_alerts() -> dict[str, Any]:
        triggered = c().alerts.evaluate_rules()
        return {"triggered": triggered, "count": len(triggered)}

    @app.post("/api/alerts/{alert_id}/acknowledge")
    async def acknowledge_alert(alert_id: str) -> dict[str, Any]:
        ok = c().storage.acknowledge_alert(alert_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Alert not found")
        return {"acknowledged": True, "alert_id": alert_id}

    @app.post("/api/alerts/rules")
    async def upsert_alert_rule(req: AlertRuleUpsertRequest) -> dict[str, Any]:
        c().storage.upsert_alert_rule(req.model_dump())
        return {"status": "saved", "rule_id": req.rule_id}

    # --- Settings & Connectivity ---
    @app.get("/api/settings")
    async def get_app_settings() -> dict[str, Any]:
        privacy = c().telemetry.get_privacy_config()
        groq_status, gemini_status = await asyncio.gather(
            c().providers.check_connectivity("groq"),
            c().providers.check_connectivity("gemini"),
        )
        lf_status = c().telemetry.check_langfuse_health()
        return {
            "privacy": privacy,
            "providers": [groq_status, gemini_status],
            "langfuse": lf_status,
            "telemetry_queue": c().storage.get_telemetry_stats(),
            "models": {
                "groq": cfg.groq_model,
                "gemini": cfg.gemini_model,
            },
        }

    @app.post("/api/settings/privacy")
    async def update_privacy(req: PrivacySettingsRequest) -> dict[str, Any]:
        c().storage.set_setting("external_ai_consent", req.external_ai_consent)
        c().storage.set_setting("external_langfuse_consent", req.external_langfuse_consent)
        c().storage.set_setting("metadata_only_tracing", req.metadata_only_tracing)
        c().telemetry.refresh_client()
        return {"privacy": c().telemetry.get_privacy_config()}

    @app.post("/api/telemetry/flush")
    async def flush_telemetry() -> dict[str, Any]:
        ok, err = c().telemetry.flush()
        queue_res = await c().telemetry.process_telemetry_queue(limit=50)
        return {
            "flushed": ok,
            "error": sanitize_error_message(err) if err else None,
            "queue_result": queue_res,
            "telemetry_queue": c().storage.get_telemetry_stats(),
        }

    return app


app = create_app()
