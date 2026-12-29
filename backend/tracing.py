"""Distributed tracing engine using the official Langfuse SDK and OpenTelemetry."""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from langfuse import Langfuse, propagate_attributes
from opentelemetry import trace as otel_trace

from backend.config import Settings
from backend.pricing import estimate_cost
from backend.security import (
    apply_telemetry_privacy,
    sanitize_error_message,
    sanitize_value,
)
from backend.storage import Storage

logger = logging.getLogger(__name__)

# ContextVars for async-safe parent-child span propagation
_current_trace_ctx: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "tracepilot_trace_ctx", default=None
)
_current_obs_stack: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar(
    "tracepilot_obs_stack", default=()
)


def get_current_trace_id() -> str | None:
    ctx = _current_trace_ctx.get()
    return ctx["trace_id"] if ctx else None


def get_current_parent_observation_id() -> str | None:
    stack = _current_obs_stack.get()
    return stack[-1] if stack else None


class TelemetryManager:
    """Manages Langfuse SDK client, privacy policy, and durable telemetry delivery."""

    def __init__(self, settings: Settings, storage: Storage) -> None:
        self.settings = settings
        self.storage = storage
        self._client: Langfuse | None = None
        self._last_error: str | None = None
        self._init_client()

    def _secrets_list(self) -> list[str]:
        return [
            s
            for s in (
                self.settings.groq_api_key,
                self.settings.gemini_api_key,
                self.settings.langfuse_secret_key,
                self.settings.langfuse_public_key,
            )
            if s
        ]

    def get_privacy_config(self) -> dict[str, bool]:
        ext_ai = self.storage.get_setting("external_ai_consent", self.settings.external_ai_consent)
        ext_lf = self.storage.get_setting(
            "external_langfuse_consent", self.settings.external_langfuse_consent
        )
        meta_only = self.storage.get_setting(
            "metadata_only_tracing", self.settings.metadata_only_tracing
        )
        return {
            "external_ai_consent": bool(ext_ai),
            "external_langfuse_consent": bool(ext_lf),
            "metadata_only_tracing": bool(meta_only),
        }

    def is_langfuse_export_allowed(self) -> tuple[bool, str | None]:
        if not self.settings.langfuse_public_key or not self.settings.langfuse_secret_key:
            return False, "Langfuse API keys not configured"
        privacy = self.get_privacy_config()
        if self.settings.is_langfuse_external() and not privacy["external_langfuse_consent"]:
            return False, "External Langfuse consent not granted"
        return True, None

    def _init_client(self) -> None:
        allowed, reason = self.is_langfuse_export_allowed()
        if not allowed:
            self._client = None
            self._last_error = reason
            return
        try:
            self._client = Langfuse(
                public_key=self.settings.langfuse_public_key,
                secret_key=self.settings.langfuse_secret_key,
                base_url=self.settings.langfuse_base_url,
                flush_at=20,
                flush_interval=2.0,
                timeout=10,
                environment="local",
            )
            self._last_error = None
        except Exception as exc:
            self._client = None
            self._last_error = sanitize_error_message(exc, self._secrets_list())

    def refresh_client(self) -> None:
        if self._client is not None:
            try:
                self._client.flush()
            except Exception:
                pass
        self._init_client()

    @property
    def client(self) -> Langfuse | None:
        allowed, _ = self.is_langfuse_export_allowed()
        if not allowed:
            return None
        if self._client is None:
            self._init_client()
        return self._client

    def check_langfuse_health(self) -> dict[str, Any]:
        allowed, reason = self.is_langfuse_export_allowed()
        health_url = f"{self.settings.langfuse_base_url.rstrip('/')}/api/public/health"
        reachable = False
        auth_ok = False
        detail = reason

        try:
            with httpx.Client(timeout=3.0) as http:
                resp = http.get(health_url)
                reachable = resp.status_code < 400
        except Exception as exc:
            detail = sanitize_error_message(exc, self._secrets_list())

        if reachable and allowed and self.client is not None:
            try:
                auth_ok = bool(self.client.auth_check())
                if auth_ok:
                    detail = "Connected and authenticated"
                else:
                    detail = "Langfuse reachable, but auth_check returned false"
            except Exception as exc:
                detail = sanitize_error_message(exc, self._secrets_list())

        return {
            "configured": bool(
                self.settings.langfuse_public_key and self.settings.langfuse_secret_key
            ),
            "export_allowed": allowed,
            "is_external": self.settings.is_langfuse_external(),
            "base_url": self.settings.langfuse_base_url,
            "reachable": reachable,
            "authenticated": auth_ok,
            "detail": detail,
        }

    def verify_trace_in_langfuse(self, langfuse_trace_id: str) -> tuple[bool, str | None]:
        """Verify actual trace ingestion via Langfuse v4/v5 observation readback API."""
        if not langfuse_trace_id or self.client is None:
            return False, "Langfuse client unavailable"
        try:
            for page in self.client.iter_observation_pages(trace_id=langfuse_trace_id, limit=5):
                if getattr(page, "data", None):
                    return True, None
            # Fallback for Langfuse v3 deployments
            url = f"{self.settings.langfuse_base_url.rstrip('/')}/api/public/traces/{langfuse_trace_id}"
            with httpx.Client(timeout=5.0) as http:
                resp = http.get(
                    url,
                    auth=(self.settings.langfuse_public_key, self.settings.langfuse_secret_key),
                )
            if resp.status_code == 200 and resp.json().get("id") == langfuse_trace_id:
                return True, None
            return False, "Trace observations not yet visible in Langfuse readback"
        except Exception as exc:
            return False, sanitize_error_message(exc, self._secrets_list())

    def record_score(
        self,
        *,
        trace_id: str,
        name: str,
        value: float | str,
        data_type: str = "NUMERIC",
        comment: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> bool:
        """Record an evaluation score on the actual Langfuse trace."""
        if self.client is None:
            return False
        try:
            self.client.create_score(
                trace_id=trace_id,
                name=name,
                value=value,
                data_type=data_type,  # type: ignore[arg-type]
                comment=comment,
                metadata=sanitize_value(metadata, extra_secrets=self._secrets_list())
                if metadata
                else None,
            )
            self.client.flush()
            return True
        except Exception as exc:
            logger.warning(
                "Failed to record Langfuse score: %s",
                sanitize_error_message(exc, self._secrets_list()),
            )
            return False

    def flush(self) -> tuple[bool, str | None]:
        if self.client is None:
            return False, self._last_error or "Langfuse client disabled"
        try:
            self.client.flush()
            return True, None
        except Exception as exc:
            err = sanitize_error_message(exc, self._secrets_list())
            self._last_error = err
            return False, err

    def shutdown(self) -> None:
        if self._client is not None:
            try:
                self._client.flush()
                self._client.shutdown()
            except Exception as exc:
                logger.warning(
                    "Langfuse shutdown warning: %s",
                    sanitize_error_message(exc, self._secrets_list()),
                )

    @contextmanager
    def start_trace(
        self,
        *,
        name: str,
        workflow: str | None = None,
        session_id: str | None = None,
        user_id: str | None = None,
        prompt_name: str | None = None,
        prompt_version: int | None = None,
        requested_provider: str | None = None,
        requested_model: str | None = None,
        is_fault_injection: bool = False,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Start a distributed trace backed by Langfuse OTel spans and SQLite."""
        trace_id = Langfuse.create_trace_id() if self.client else uuid.uuid4().hex
        start_dt = datetime.now(UTC)
        start_perf = time.perf_counter()
        privacy = self.get_privacy_config()
        secrets = self._secrets_list()

        safe_input = sanitize_value(
            input_data,
            extra_secrets=secrets,
            mask_pii=True,
            max_chars=self.settings.max_payload_chars,
        )
        export_input = apply_telemetry_privacy(
            input_data,
            metadata_only=privacy["metadata_only_tracing"],
            extra_secrets=secrets,
            max_chars=self.settings.max_payload_chars,
        )
        safe_meta = sanitize_value(metadata or {}, extra_secrets=secrets)
        if prompt_name:
            safe_meta["prompt_name"] = prompt_name
        if prompt_version is not None:
            safe_meta["prompt_version"] = prompt_version
        if is_fault_injection:
            safe_meta["is_fault_injection"] = True
        export_meta = (
            {
                k: v
                for k, v in safe_meta.items()
                if k not in {"query", "prompt", "response", "text", "messages", "primary_error"}
            }
            if privacy["metadata_only_tracing"]
            else safe_meta
        )

        ctx_state: dict[str, Any] = {
            "trace_id": trace_id,
            "langfuse_trace_id": trace_id,
            "name": name,
            "workflow": workflow,
            "session_id": session_id,
            "user_id": user_id or "anon-user",
            "prompt_name": prompt_name,
            "prompt_version": prompt_version,
            "requested_provider": requested_provider,
            "requested_model": requested_model,
            "provider": None,
            "model": None,
            "status": "success",
            "is_fault_injection": is_fault_injection,
            "error_category": None,
            "error_message": None,
            "retry_count": 0,
            "fallback_used": False,
            "llm_latency_ms": 0.0,
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
            "reasoning_tokens": None,
            "cached_tokens": None,
            "estimated_cost_usd": None,
            "output": None,
            "metadata": safe_meta,
            "langfuse_url": None,
        }

        token_ctx = _current_trace_ctx.set(ctx_state)
        langfuse_cm = None
        attr_cm = None

        # Persist initial trace row so child observations satisfy FOREIGN KEY constraint
        self.storage.save_trace(
            {
                "trace_id": trace_id,
                "langfuse_trace_id": trace_id if self.client is not None else None,
                "name": name,
                "workflow": workflow,
                "session_id": session_id,
                "user_id": ctx_state["user_id"],
                "requested_provider": requested_provider,
                "requested_model": requested_model,
                "status": "running",
                "is_fault_injection": is_fault_injection,
                "start_time": start_dt.isoformat(),
                "prompt_name": prompt_name,
                "prompt_version": prompt_version,
                "delivery_status": "pending",
                "metadata": safe_meta,
                "input": safe_input,
                "created_at": start_dt.isoformat(),
            }
        )

        try:
            if self.client is not None:
                try:
                    langfuse_cm = self.client.start_as_current_observation(
                        trace_context={"trace_id": trace_id},
                        name=name,
                        as_type="chain",
                        input=export_input,
                        metadata=export_meta,
                        version=str(prompt_version) if prompt_version is not None else None,
                    )
                    root_span = langfuse_cm.__enter__()
                    attr_cm = propagate_attributes(
                        user_id=ctx_state["user_id"],
                        session_id=session_id,
                        trace_name=name,
                        metadata={k: str(v) for k, v in export_meta.items() if v is not None},
                        tags=[workflow] if workflow else None,
                    )
                    attr_cm.__enter__()
                    ctx_state["langfuse_url"] = self.client.get_trace_url(trace_id=trace_id)
                    ctx_state["_root_span"] = root_span
                except Exception as exc:
                    logger.warning(
                        "Langfuse root span start failed: %s", sanitize_error_message(exc, secrets)
                    )
                    langfuse_cm = None
                    attr_cm = None

            yield ctx_state

        except Exception as exc:
            ctx_state["status"] = "error"
            ctx_state["error_category"] = type(exc).__name__
            ctx_state["error_message"] = sanitize_error_message(exc, secrets)
            raise
        finally:
            end_dt = datetime.now(UTC)
            duration_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)

            # Compute cost if model & tokens are known
            if ctx_state.get("model") and ctx_state.get("input_tokens") is not None:
                pricing = self.storage.get_pricing(ctx_state["model"])
                ctx_state["estimated_cost_usd"] = estimate_cost(
                    input_tokens=ctx_state["input_tokens"],
                    output_tokens=ctx_state["output_tokens"],
                    pricing=pricing,
                )

            safe_output = sanitize_value(
                ctx_state.get("output"),
                extra_secrets=secrets,
                mask_pii=True,
                max_chars=self.settings.max_payload_chars,
            )
            export_output = apply_telemetry_privacy(
                ctx_state.get("output"),
                metadata_only=privacy["metadata_only_tracing"],
                extra_secrets=secrets,
                max_chars=self.settings.max_payload_chars,
            )

            # Close Langfuse context managers
            if attr_cm is not None:
                try:
                    attr_cm.__exit__(None, None, None)
                except Exception:
                    pass
            if langfuse_cm is not None:
                try:
                    root_span = ctx_state.pop("_root_span", None)
                    if root_span is not None:
                        root_span.update(
                            output=export_output,
                            level="ERROR" if ctx_state["status"] == "error" else "DEFAULT",
                            status_message=ctx_state.get("error_message"),
                        )
                    langfuse_cm.__exit__(None, None, None)
                except Exception:
                    pass
            else:
                ctx_state.pop("_root_span", None)

            delivery_status = "pending"
            last_err: str | None = None
            if self.client is not None:
                flushed, flush_err = self.flush()
                if flushed:
                    delivery_status = "exported"
                else:
                    delivery_status = "failed_delivery"
                    last_err = flush_err
            else:
                _, last_err = self.is_langfuse_export_allowed()

            trace_record = {
                "trace_id": trace_id,
                "langfuse_trace_id": trace_id if self.client is not None else None,
                "name": name,
                "workflow": workflow,
                "session_id": session_id,
                "user_id": ctx_state["user_id"],
                "requested_provider": ctx_state.get("requested_provider"),
                "requested_model": ctx_state.get("requested_model"),
                "provider": ctx_state.get("provider"),
                "model": ctx_state.get("model"),
                "status": ctx_state["status"],
                "is_fault_injection": ctx_state.get("is_fault_injection", False),
                "start_time": start_dt.isoformat(),
                "end_time": end_dt.isoformat(),
                "duration_ms": duration_ms,
                "llm_latency_ms": round(ctx_state.get("llm_latency_ms") or 0.0, 2),
                "input_tokens": ctx_state.get("input_tokens"),
                "output_tokens": ctx_state.get("output_tokens"),
                "total_tokens": ctx_state.get("total_tokens"),
                "reasoning_tokens": ctx_state.get("reasoning_tokens"),
                "cached_tokens": ctx_state.get("cached_tokens"),
                "estimated_cost_usd": ctx_state.get("estimated_cost_usd"),
                "prompt_name": prompt_name,
                "prompt_version": prompt_version,
                "error_category": ctx_state.get("error_category"),
                "error_message": ctx_state.get("error_message"),
                "retry_count": ctx_state.get("retry_count", 0),
                "fallback_used": ctx_state.get("fallback_used", False),
                "delivery_status": delivery_status,
                "metadata": ctx_state.get("metadata"),
                "input": safe_input,
                "output": safe_output,
                "langfuse_url": ctx_state.get("langfuse_url"),
                "created_at": start_dt.isoformat(),
            }
            self.storage.save_trace(trace_record)

            # Enqueue for durable verification/retry
            self.storage.enqueue_telemetry(
                trace_id=trace_id,
                idempotency_key=f"trace-{trace_id}",
                payload={"trace_id": trace_id, "langfuse_trace_id": trace_id},
                status=delivery_status,
                last_error=last_err,
            )

            _current_trace_ctx.reset(token_ctx)

    @contextmanager
    def start_observation(
        self,
        *,
        name: str,
        obs_type: str = "span",
        provider: str | None = None,
        model: str | None = None,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Create a child observation (span, generation, retriever, tool, evaluator, retry, fallback)."""
        trace_ctx = _current_trace_ctx.get()
        trace_id = trace_ctx["trace_id"] if trace_ctx else uuid.uuid4().hex
        parent_id = get_current_parent_observation_id()
        obs_id = uuid.uuid4().hex[:16]
        start_dt = datetime.now(UTC)
        start_perf = time.perf_counter()
        privacy = self.get_privacy_config()
        secrets = self._secrets_list()

        safe_input = sanitize_value(
            input_data,
            extra_secrets=secrets,
            mask_pii=True,
            max_chars=self.settings.max_payload_chars,
        )
        export_input = apply_telemetry_privacy(
            input_data,
            metadata_only=privacy["metadata_only_tracing"],
            extra_secrets=secrets,
            max_chars=self.settings.max_payload_chars,
        )
        safe_meta = sanitize_value(metadata or {}, extra_secrets=secrets)

        obs_state: dict[str, Any] = {
            "observation_id": obs_id,
            "trace_id": trace_id,
            "parent_observation_id": parent_id,
            "name": name,
            "obs_type": obs_type,
            "provider": provider,
            "model": model,
            "status": "success",
            "level": "DEFAULT",
            "status_message": None,
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
            "reasoning_tokens": None,
            "cached_tokens": None,
            "output": None,
            "metadata": safe_meta,
        }

        stack_token = _current_obs_stack.set(_current_obs_stack.get() + (obs_id,))
        lf_obs_cm = None
        lf_obs = None

        # Map internal obs_type to valid Langfuse as_type
        lf_type = (
            obs_type
            if obs_type
            in {
                "generation",
                "embedding",
                "span",
                "agent",
                "tool",
                "chain",
                "retriever",
                "evaluator",
                "guardrail",
            }
            else "span"
        )

        try:
            if self.client is not None and otel_trace.get_current_span().is_recording():
                try:
                    lf_obs_cm = self.client.start_as_current_observation(
                        name=name,
                        as_type=lf_type,  # type: ignore[arg-type]
                        input=export_input,
                        metadata=safe_meta,
                        model=model,
                    )
                    lf_obs = lf_obs_cm.__enter__()
                except Exception as exc:
                    logger.debug("Langfuse child observation start skipped: %s", exc)
                    lf_obs_cm = None
                    lf_obs = None

            yield obs_state

        except Exception as exc:
            obs_state["status"] = "error"
            obs_state["level"] = "ERROR"
            obs_state["status_message"] = sanitize_error_message(exc, secrets)
            raise
        finally:
            end_dt = datetime.now(UTC)
            duration_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)

            if trace_ctx is not None:
                if obs_type == "generation" and obs_state["status"] == "success":
                    trace_ctx["llm_latency_ms"] = (
                        trace_ctx.get("llm_latency_ms") or 0.0
                    ) + duration_ms
                    if obs_state.get("provider"):
                        trace_ctx["provider"] = obs_state["provider"]
                    if obs_state.get("model"):
                        trace_ctx["model"] = obs_state["model"]
                    for tok_key in (
                        "input_tokens",
                        "output_tokens",
                        "total_tokens",
                        "reasoning_tokens",
                        "cached_tokens",
                    ):
                        val = obs_state.get(tok_key)
                        if val is not None:
                            trace_ctx[tok_key] = (trace_ctx.get(tok_key) or 0) + val

            safe_output = sanitize_value(
                obs_state.get("output"),
                extra_secrets=secrets,
                mask_pii=True,
                max_chars=self.settings.max_payload_chars,
            )
            export_output = apply_telemetry_privacy(
                obs_state.get("output"),
                metadata_only=privacy["metadata_only_tracing"],
                extra_secrets=secrets,
                max_chars=self.settings.max_payload_chars,
            )

            if lf_obs_cm is not None:
                try:
                    if lf_obs is not None:
                        update_kwargs: dict[str, Any] = {
                            "output": export_output,
                            "level": obs_state["level"],
                            "status_message": obs_state.get("status_message"),
                        }
                        if lf_type == "generation":
                            usage = {}
                            if obs_state.get("input_tokens") is not None:
                                usage["input"] = obs_state["input_tokens"]
                            if obs_state.get("output_tokens") is not None:
                                usage["output"] = obs_state["output_tokens"]
                            if obs_state.get("total_tokens") is not None:
                                usage["total"] = obs_state["total_tokens"]
                            if usage:
                                update_kwargs["usage_details"] = usage
                            if obs_state.get("model"):
                                update_kwargs["model"] = obs_state["model"]
                        lf_obs.update(**update_kwargs)
                    lf_obs_cm.__exit__(None, None, None)
                except Exception:
                    pass

            self.storage.save_observation(
                {
                    "observation_id": obs_id,
                    "trace_id": trace_id,
                    "parent_observation_id": parent_id,
                    "name": name,
                    "obs_type": obs_type,
                    "provider": obs_state.get("provider"),
                    "model": obs_state.get("model"),
                    "status": obs_state["status"],
                    "start_time": start_dt.isoformat(),
                    "end_time": end_dt.isoformat(),
                    "duration_ms": duration_ms,
                    "input_tokens": obs_state.get("input_tokens"),
                    "output_tokens": obs_state.get("output_tokens"),
                    "total_tokens": obs_state.get("total_tokens"),
                    "reasoning_tokens": obs_state.get("reasoning_tokens"),
                    "cached_tokens": obs_state.get("cached_tokens"),
                    "level": obs_state["level"],
                    "status_message": obs_state.get("status_message"),
                    "input": safe_input,
                    "output": safe_output,
                    "metadata": obs_state.get("metadata"),
                }
            )
            _current_obs_stack.reset(stack_token)

    async def process_telemetry_queue(self, limit: int = 20) -> dict[str, int]:
        """Process pending/exported/failed telemetry queue items with exponential backoff."""
        items = self.storage.get_pending_telemetry(limit=limit)
        confirmed = 0
        failed = 0
        for item in items:
            payload = json.loads(item["payload_json"])
            lf_trace_id = payload.get("langfuse_trace_id") or item["trace_id"]
            attempts = int(item["attempts"]) + 1

            if self.client is None:
                _, reason = self.is_langfuse_export_allowed()
                backoff = min(300, 2**attempts)
                next_retry = (datetime.now(UTC) + timedelta(seconds=backoff)).isoformat()
                self.storage.update_telemetry_item(
                    item_id=item["id"],
                    status="failed_delivery",
                    attempts=attempts,
                    next_retry_at=next_retry,
                    last_error=reason,
                )
                self.storage.update_trace_delivery_status(item["trace_id"], "failed_delivery")
                failed += 1
                continue

            if item["status"] in ("pending", "failed_delivery"):
                self.flush()

            ok, err = await asyncio.to_thread(self.verify_trace_in_langfuse, lf_trace_id)
            if ok:
                lf_url = self.client.get_trace_url(trace_id=lf_trace_id)
                self.storage.update_telemetry_item(
                    item_id=item["id"],
                    status="confirmed_in_langfuse",
                    attempts=attempts,
                    next_retry_at=None,
                    last_error=None,
                )
                self.storage.update_trace_delivery_status(
                    item["trace_id"], "confirmed_in_langfuse", langfuse_url=lf_url
                )
                confirmed += 1
            else:
                backoff = min(300, 2**attempts)
                next_retry = (datetime.now(UTC) + timedelta(seconds=backoff)).isoformat()
                new_status = (
                    "exported"
                    if item["status"] == "exported" and attempts < 3
                    else "failed_delivery"
                )
                self.storage.update_telemetry_item(
                    item_id=item["id"],
                    status=new_status,
                    attempts=attempts,
                    next_retry_at=next_retry,
                    last_error=err,
                )
                self.storage.update_trace_delivery_status(item["trace_id"], new_status)
                failed += 1
        return {"processed": len(items), "confirmed": confirmed, "deferred_or_failed": failed}
