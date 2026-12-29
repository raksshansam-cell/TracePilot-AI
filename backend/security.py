"""Security, secret redaction, payload bounding, and privacy consent controls."""

from __future__ import annotations

import re
from typing import Any

# Patterns for secrets, API keys, Bearer tokens, and auth headers
_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(x-api-key\s*[:=]\s*)[^\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"\bsk-lf-[A-Za-z0-9_-]{8,}\b"), "[REDACTED_LF_SECRET]"),
    (re.compile(r"\bpk-lf-[A-Za-z0-9_-]{8,}\b"), "[REDACTED_LF_PUBLIC]"),
    (re.compile(r"\bgsk_[A-Za-z0-9]{16,}\b"), "[REDACTED_GROQ_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "[REDACTED_API_KEY]"),
]

_SENSITIVE_KEY_SUBSTRINGS = (
    "api_key",
    "secret",
    "password",
    "token",
    "authorization",
    "credential",
    "private_key",
)

# Simple PII masking patterns for optional input/output masking
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"\b(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b")


def redact_secrets(text: str, extra_secrets: list[str] | None = None) -> str:
    """Redact API keys, tokens, and authorization headers from a string."""
    if not text:
        return text
    result = text
    if extra_secrets:
        for secret in extra_secrets:
            if secret and len(secret) >= 6:
                result = result.replace(secret, "[REDACTED]")
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def mask_sensitive_text(text: str) -> str:
    """Mask common PII patterns (emails, phone numbers) in text."""
    if not text:
        return text
    masked = _EMAIL_RE.sub("[MASKED_EMAIL]", text)
    masked = _PHONE_RE.sub("[MASKED_PHONE]", masked)
    return masked


def bound_text(text: str, max_chars: int = 8000) -> str:
    """Truncate text to a safe maximum payload length."""
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + f"... [truncated {len(text) - max_chars} chars]"


def sanitize_value(
    value: Any,
    *,
    extra_secrets: list[str] | None = None,
    mask_pii: bool = True,
    max_chars: int = 8000,
) -> Any:
    """Recursively redact secrets, mask PII, and bound payload sizes."""
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = redact_secrets(value, extra_secrets=extra_secrets)
        if mask_pii:
            cleaned = mask_sensitive_text(cleaned)
        return bound_text(cleaned, max_chars=max_chars)
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if any(sub in key_str.lower() for sub in _SENSITIVE_KEY_SUBSTRINGS) and (
                "token" not in key_str.lower()
                or "auth" in key_str.lower()
                or "secret" in key_str.lower()
            ):
                # Preserve numeric token counts like input_tokens/output_tokens
                if not isinstance(v, (int, float)):
                    sanitized[key_str] = "[REDACTED]"
                    continue
            sanitized[key_str] = sanitize_value(
                v, extra_secrets=extra_secrets, mask_pii=mask_pii, max_chars=max_chars
            )
        return sanitized
    if isinstance(value, list):
        return [
            sanitize_value(
                item, extra_secrets=extra_secrets, mask_pii=mask_pii, max_chars=max_chars
            )
            for item in value[:100]
        ]
    return value


def sanitize_error_message(err: Exception | str, extra_secrets: list[str] | None = None) -> str:
    """Produce a sanitized error string safe for API responses and traces."""
    raw = str(err)
    return bound_text(redact_secrets(raw, extra_secrets=extra_secrets), max_chars=500)


def apply_telemetry_privacy(
    payload: Any,
    *,
    metadata_only: bool,
    extra_secrets: list[str] | None = None,
    max_chars: int = 8000,
) -> Any:
    """Apply metadata-only policy or sanitize/mask full content before export."""
    if payload is None:
        return None
    if metadata_only:
        if isinstance(payload, str):
            return {"redacted": True, "char_length": len(payload), "mode": "metadata_only"}
        if isinstance(payload, dict):
            return {
                "redacted": True,
                "keys": list(payload.keys())[:25],
                "mode": "metadata_only",
            }
        return {"redacted": True, "type": type(payload).__name__, "mode": "metadata_only"}
    return sanitize_value(payload, extra_secrets=extra_secrets, mask_pii=True, max_chars=max_chars)
