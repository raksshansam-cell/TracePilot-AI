"""AI provider integrations for Groq and Gemini with retries, fallback, and tracing."""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from typing import Any

import httpx

from backend.config import Settings
from backend.security import sanitize_error_message
from backend.tracing import TelemetryManager, _current_trace_ctx


class ProviderError(Exception):
    """Categorized, sanitized provider error."""

    def __init__(
        self,
        category: str,
        message: str,
        *,
        retryable: bool = False,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.retryable = retryable
        self.retry_after = retry_after


@dataclass
class GenerationResult:
    text: str
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    reasoning_tokens: int | None
    cached_tokens: int | None
    finish_reason: str | None
    truncated: bool
    retry_count: int
    fallback_used: bool


def _parse_retry_after(header_val: str | None) -> float | None:
    if not header_val:
        return None
    try:
        return max(0.1, min(30.0, float(header_val.strip())))
    except ValueError:
        return None


def _categorize_http_error(
    status_code: int, detail: str, retry_after: float | None = None
) -> ProviderError:
    if status_code == 429:
        return ProviderError(
            "RateLimitError",
            f"Rate limited (429): {detail}",
            retryable=True,
            retry_after=retry_after,
        )
    if status_code in (401, 403):
        return ProviderError(
            "AuthError", f"Authentication failed ({status_code}): {detail}", retryable=False
        )
    if status_code >= 500:
        return ProviderError(
            "ProviderUnavailableError",
            f"Provider server error ({status_code}): {detail}",
            retryable=True,
        )
    return ProviderError(
        "BadRequestError", f"Provider rejected request ({status_code}): {detail}", retryable=False
    )


class ProviderManager:
    """Executes bounded, instrumented LLM calls against Groq and Gemini."""

    def __init__(self, settings: Settings, telemetry: TelemetryManager) -> None:
        self.settings = settings
        self.telemetry = telemetry

    def _secrets(self) -> list[str]:
        return [s for s in (self.settings.groq_api_key, self.settings.gemini_api_key) if s]

    def get_default_model(self, provider: str) -> str:
        if provider == "groq":
            return self.settings.groq_model
        if provider == "gemini":
            return self.settings.gemini_model
        raise ProviderError("BadRequestError", f"Unsupported provider: {provider}")

    def is_configured(self, provider: str) -> bool:
        if provider == "groq":
            return bool(self.settings.groq_api_key.strip())
        if provider == "gemini":
            return bool(self.settings.gemini_api_key.strip())
        return False

    async def check_connectivity(self, provider: str) -> dict[str, Any]:
        configured = self.is_configured(provider)
        if not configured:
            return {
                "provider": provider,
                "configured": False,
                "reachable": False,
                "model": self.get_default_model(provider),
                "detail": "API key not configured",
            }
        privacy = self.telemetry.get_privacy_config()
        if not privacy["external_ai_consent"]:
            return {
                "provider": provider,
                "configured": True,
                "reachable": False,
                "model": self.get_default_model(provider),
                "detail": "External AI consent is disabled in privacy settings",
            }
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                if provider == "groq":
                    resp = await client.get(
                        f"{self.settings.groq_base_url.rstrip('/')}/models",
                        headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
                    )
                else:
                    resp = await client.get(
                        f"{self.settings.gemini_base_url.rstrip('/')}/models",
                        params={"key": self.settings.gemini_api_key},
                    )
                if resp.status_code < 400:
                    return {
                        "provider": provider,
                        "configured": True,
                        "reachable": True,
                        "model": self.get_default_model(provider),
                        "detail": "Connected",
                    }
                return {
                    "provider": provider,
                    "configured": True,
                    "reachable": False,
                    "model": self.get_default_model(provider),
                    "detail": f"HTTP {resp.status_code}",
                }
        except Exception as exc:
            return {
                "provider": provider,
                "configured": True,
                "reachable": False,
                "model": self.get_default_model(provider),
                "detail": sanitize_error_message(exc, self._secrets()),
            }

    async def _call_groq(
        self,
        *,
        messages: list[dict[str, str]],
        model: str,
        temperature: float,
        max_tokens: int,
        timeout_s: float,
    ) -> GenerationResult:
        if not self.settings.groq_api_key.strip():
            raise ProviderError("AuthError", "GROQ_API_KEY is not configured", retryable=False)

        url = f"{self.settings.groq_base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.settings.groq_api_key}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                resp = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "TimeoutError", f"Groq request timed out after {timeout_s}s", retryable=True
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                "ProviderUnavailableError",
                sanitize_error_message(exc, self._secrets()),
                retryable=True,
            ) from exc

        if resp.status_code >= 400:
            retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
            detail = sanitize_error_message(resp.text[:300], self._secrets())
            raise _categorize_http_error(resp.status_code, detail, retry_after=retry_after)

        data = resp.json()
        choices = data.get("choices") or []
        choice = choices[0] if choices else {}
        text = (choice.get("message") or {}).get("content") or ""
        finish_reason = choice.get("finish_reason")
        usage = data.get("usage") or {}
        completion_details = usage.get("completion_tokens_details") or {}
        prompt_details = usage.get("prompt_tokens_details") or {}

        return GenerationResult(
            text=text,
            provider="groq",
            model=data.get("model") or model,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            total_tokens=usage.get("total_tokens"),
            reasoning_tokens=completion_details.get("reasoning_tokens"),
            cached_tokens=prompt_details.get("cached_tokens"),
            finish_reason=finish_reason,
            truncated=finish_reason == "length",
            retry_count=0,
            fallback_used=False,
        )

    async def _call_gemini(
        self,
        *,
        messages: list[dict[str, str]],
        model: str,
        temperature: float,
        max_tokens: int,
        timeout_s: float,
    ) -> GenerationResult:
        if not self.settings.gemini_api_key.strip():
            raise ProviderError("AuthError", "GEMINI_API_KEY is not configured", retryable=False)

        url = f"{self.settings.gemini_base_url.rstrip('/')}/models/{model}:generateContent"
        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        contents = [
            {
                "role": "model" if m.get("role") == "assistant" else "user",
                "parts": [{"text": m["content"]}],
            }
            for m in messages
            if m.get("role") != "system"
        ]
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}

        try:
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                resp = await client.post(
                    url, params={"key": self.settings.gemini_api_key}, json=payload
                )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "TimeoutError", f"Gemini request timed out after {timeout_s}s", retryable=True
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                "ProviderUnavailableError",
                sanitize_error_message(exc, self._secrets()),
                retryable=True,
            ) from exc

        if resp.status_code >= 400:
            retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
            detail = sanitize_error_message(resp.text[:300], self._secrets())
            raise _categorize_http_error(resp.status_code, detail, retry_after=retry_after)

        data = resp.json()
        candidates = data.get("candidates") or []
        candidate = candidates[0] if candidates else {}
        parts = ((candidate.get("content") or {}).get("parts")) or []
        text = "".join(p.get("text", "") for p in parts)
        finish_reason = candidate.get("finishReason")
        usage = data.get("usageMetadata") or {}

        return GenerationResult(
            text=text,
            provider="gemini",
            model=model,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
            total_tokens=usage.get("totalTokenCount"),
            reasoning_tokens=usage.get("thoughtsTokenCount"),
            cached_tokens=usage.get("cachedContentTokenCount"),
            finish_reason=finish_reason,
            truncated=finish_reason == "MAX_TOKENS",
            retry_count=0,
            fallback_used=False,
        )

    async def _attempt_single(
        self,
        *,
        provider: str,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        timeout_s: float,
        attempt_num: int,
        is_fallback: bool = False,
    ) -> GenerationResult:
        obs_name = f"llm.{provider}.{'fallback' if is_fallback else f'attempt_{attempt_num}'}"
        obs_type = "generation"
        with self.telemetry.start_observation(
            name=obs_name,
            obs_type=obs_type,
            provider=provider,
            model=model,
            input_data={"messages": messages, "temperature": temperature, "max_tokens": max_tokens},
            metadata={"attempt": attempt_num, "is_fallback": is_fallback},
        ) as obs:
            if provider == "groq":
                result = await self._call_groq(
                    messages=messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout_s=timeout_s,
                )
            elif provider == "gemini":
                result = await self._call_gemini(
                    messages=messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout_s=timeout_s,
                )
            else:
                raise ProviderError("BadRequestError", f"Unknown provider: {provider}")

            obs["provider"] = result.provider
            obs["model"] = result.model
            obs["input_tokens"] = result.input_tokens
            obs["output_tokens"] = result.output_tokens
            obs["total_tokens"] = result.total_tokens
            obs["reasoning_tokens"] = result.reasoning_tokens
            obs["cached_tokens"] = result.cached_tokens
            obs["output"] = {
                "text": result.text,
                "finish_reason": result.finish_reason,
                "truncated": result.truncated,
            }
            return result

    async def generate(
        self,
        *,
        provider: str,
        model: str | None = None,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 800,
        max_retries: int = 2,
        timeout_s: float = 25.0,
        allow_fallback: bool = True,
        simulate_failure: bool = False,
    ) -> GenerationResult:
        """Execute an LLM call with bounded retries, exponential backoff + jitter, and fallback."""
        privacy = self.telemetry.get_privacy_config()
        if not privacy["external_ai_consent"]:
            raise ProviderError(
                "ConsentRequiredError",
                "External AI consent is disabled. Enable external AI consent in Settings before calling providers.",
                retryable=False,
            )

        target_model = model or self.get_default_model(provider)
        trace_ctx = _current_trace_ctx.get()
        retries_used = 0
        last_err: ProviderError | None = None

        for attempt in range(1, max_retries + 2):
            try:
                if simulate_failure:
                    raise ProviderError(
                        "FaultInjectionError",
                        f"Explicit fault-injection test failure on {provider}/{target_model}",
                        retryable=True,
                    )
                result = await self._attempt_single(
                    provider=provider,
                    model=target_model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout_s=timeout_s,
                    attempt_num=attempt,
                    is_fallback=False,
                )
                result.retry_count = retries_used
                if trace_ctx is not None:
                    trace_ctx["retry_count"] = (trace_ctx.get("retry_count") or 0) + retries_used
                return result
            except ProviderError as exc:
                last_err = exc
                if not exc.retryable or attempt > max_retries:
                    break
                retries_used += 1
                delay = (
                    exc.retry_after
                    if exc.retry_after is not None
                    else min(8.0, (0.5 * (2 ** (attempt - 1))) + random.uniform(0.05, 0.35))
                )
                with self.telemetry.start_observation(
                    name=f"retry.{provider}.attempt_{attempt}",
                    obs_type="retry",
                    provider=provider,
                    model=target_model,
                    metadata={"delay_s": round(delay, 3), "category": exc.category},
                ) as retry_obs:
                    retry_obs["status"] = "warning"
                    retry_obs["level"] = "WARNING"
                    retry_obs["status_message"] = str(exc)
                await asyncio.sleep(delay)

        if allow_fallback:
            fallback_provider = "gemini" if provider == "groq" else "groq"
            if self.is_configured(fallback_provider):
                fallback_model = self.get_default_model(fallback_provider)
                with self.telemetry.start_observation(
                    name=f"fallback.{provider}_to_{fallback_provider}",
                    obs_type="fallback",
                    provider=fallback_provider,
                    model=fallback_model,
                    metadata={"primary_provider": provider, "primary_error": str(last_err)},
                ) as fb_obs:
                    fb_obs["level"] = "WARNING"
                    fb_obs["status_message"] = (
                        f"Falling back from {provider} to {fallback_provider}"
                    )
                    result = await self._attempt_single(
                        provider=fallback_provider,
                        model=fallback_model,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout_s=timeout_s,
                        attempt_num=1,
                        is_fallback=True,
                    )
                    result.retry_count = retries_used
                    result.fallback_used = True
                    if trace_ctx is not None:
                        trace_ctx["retry_count"] = (
                            trace_ctx.get("retry_count") or 0
                        ) + retries_used
                        trace_ctx["fallback_used"] = True
                    return result

        if trace_ctx is not None:
            trace_ctx["retry_count"] = (trace_ctx.get("retry_count") or 0) + retries_used
        assert last_err is not None
        raise last_err
