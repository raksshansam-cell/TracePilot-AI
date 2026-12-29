"""Deterministic evidence validation, Unicode hyphen normalization, and refund policy checks."""

from __future__ import annotations

import re
from typing import Any

# Common Unicode hyphen/dash characters that LLMs emit inside citations like [POL‑REFUND‑01]
_UNICODE_HYPHENS_RE = re.compile(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d]")
_BRACKET_ID_RE = re.compile(r"\[([A-Za-z]{2,5}-[A-Za-z]+-\d{2})\]")


def normalize_hyphens(text: str) -> str:
    """Normalize Unicode hyphens and dashes to ASCII '-'."""
    return _UNICODE_HYPHENS_RE.sub("-", text)


def validate_citations(text: str, available_ids: list[str]) -> dict[str, Any]:
    """Validate bracketed citations after normalizing Unicode hyphens."""
    norm_text = normalize_hyphens(text)
    norm_available = {
        normalize_hyphens(aid).upper(): normalize_hyphens(aid) for aid in available_ids
    }
    found_raw = _BRACKET_ID_RE.findall(norm_text)
    found_norm = list(dict.fromkeys(f"[{fid.upper()}]" for fid in found_raw))
    valid_ids: list[str] = []
    invalid_ids: list[str] = []

    for fid in found_raw:
        key = fid.upper()
        if key in norm_available:
            if norm_available[key] not in valid_ids:
                valid_ids.append(norm_available[key])
        else:
            tag = f"[{key}]"
            if tag not in invalid_ids:
                invalid_ids.append(tag)

    # Also match bare IDs without brackets if present in normalized text
    for key, orig in norm_available.items():
        if key in norm_text.upper() and orig not in valid_ids:
            valid_ids.append(orig)

    return {
        "valid": len(valid_ids) > 0 and len(invalid_ids) == 0,
        "cited_ids": valid_ids,
        "invalid_cited_ids": invalid_ids,
        "available_ids": available_ids,
        "raw_bracket_tags": found_norm,
    }


def assess_refund_ticket(query: str) -> dict[str, Any]:
    """Deterministically assess ticket facts against POL-REFUND-01."""
    norm = normalize_hyphens(query).lower()
    contradictions: list[str] = []
    missing_fields: list[str] = []

    has_monthly = bool(re.search(r"\bmonthly\b", norm))
    has_annual = bool(re.search(r"\bannual(?:ly)?\b|\byearly\b", norm))
    if has_monthly and has_annual:
        plan_type = "ambiguous"
        contradictions.append("Ticket mentions both monthly and annual plans")
    elif has_monthly:
        plan_type = "monthly"
    elif has_annual:
        plan_type = "annual"
    else:
        plan_type = "missing"
        missing_fields.append("plan_type (monthly or annual)")

    mentions_duplicate = bool(
        re.search(
            r"\b(double[- ]charged|charged twice|billed twice|duplicate charge|twice on)\b",
            norm,
        )
    )
    mentions_recurring = bool(
        re.search(
            r"\b(recurring|renewal|renewed|auto[- ]?renew|monthly bill|monthly charge|subscription renewal)\b",
            norm,
        )
    )
    mentions_initial = bool(
        re.search(
            r"\b(initial purchase|original purchase|first purchase|originally purchased|"
            r"signed up|sign[- ]up|subscription start|started (?:my |the |our )?subscription)\b",
            norm,
        )
    )

    _INITIAL_CLAUSE_RE = re.compile(
        r"\b(initial purchase|original purchase|first purchase|originally purchased|"
        r"purchased|bought|signed up|sign[- ]up|subscription start|"
        r"started (?:my |the |our )?subscription)\b"
    )
    _NON_INITIAL_CLAUSE_RE = re.compile(
        r"\b(recurring|renewal|renewed|auto[- ]?renew|monthly bill|monthly charge|"
        r"subscription renewal|double[- ]charged|charged twice|billed twice|duplicate charge)\b"
    )

    day_matches = [int(m) for m in re.findall(r"\b(\d+)\s*(?:calendar\s*)?days?\b", norm)]
    if len(set(day_matches)) > 1:
        contradictions.append(f"Conflicting day counts mentioned: {day_matches}")

    initial_day_matches: list[int] = []
    for clause in re.split(r"[.!?;,]+|\band\b|\bbut\b", norm):
        clause_days = [int(m) for m in re.findall(r"\b(\d+)\s*(?:calendar\s*)?days?\b", clause)]
        if not clause_days:
            continue
        if _INITIAL_CLAUSE_RE.search(clause) and not _NON_INITIAL_CLAUSE_RE.search(clause):
            initial_day_matches.extend(clause_days)

    days_since_initial: int | None = None
    mentions_recurring_only = mentions_recurring and not mentions_initial
    if initial_day_matches and len(set(day_matches)) <= 1:
        days_since_initial = initial_day_matches[0]
    elif mentions_recurring_only:
        missing_fields.append("initial purchase date (only recurring billing date mentioned)")
    elif day_matches:
        missing_fields.append(
            "days since initial purchase (mentioned date is not tied to original purchase or subscription start)"
        )
    else:
        missing_fields.append("days since initial purchase")

    usage_matches = [
        int(m.replace(",", ""))
        for m in re.findall(r"\b(\d[\d,]*)\s*(?:api\s*)?(?:requests?|calls?)\b", norm)
    ]
    if len(set(usage_matches)) > 1:
        contradictions.append(f"Conflicting API usage counts mentioned: {usage_matches}")
    api_usage = usage_matches[0] if usage_matches else None

    if plan_type == "monthly" and api_usage is None and not mentions_duplicate:
        missing_fields.append("total API usage (requests)")

    if contradictions:
        outcome = "clarification_required"
    elif mentions_duplicate:
        outcome = "not_covered_by_policy"
    elif plan_type in ("missing", "ambiguous"):
        outcome = "clarification_required"
    elif plan_type == "monthly":
        if mentions_recurring_only or days_since_initial is None or api_usage is None:
            outcome = "clarification_required"
        elif days_since_initial <= 14 and api_usage < 10_000:
            outcome = "eligible"
        else:
            outcome = "ineligible"
    else:  # annual
        if mentions_recurring_only or days_since_initial is None:
            outcome = "clarification_required"
        elif days_since_initial <= 30:
            outcome = "eligible"
        else:
            outcome = "ineligible"

    return {
        "plan_type": plan_type,
        "days_since_initial_purchase": days_since_initial,
        "mentions_recurring_billing_only": mentions_recurring_only,
        "api_usage_requests": api_usage,
        "mentions_duplicate_charge": mentions_duplicate,
        "contradictions": contradictions,
        "missing_fields": missing_fields,
        "deterministic_outcome": outcome,
    }


def validate_support_response(
    *,
    query: str,
    response_text: str,
    retrieved_policies: list[dict[str, str]],
) -> dict[str, Any]:
    """Validate support response for citation validity AND factual grounding."""
    available_ids = [p["id"] for p in retrieved_policies]
    cit = validate_citations(response_text, available_ids)
    is_refund_query = "POL-REFUND-01" in available_ids or any(
        k in query.lower() for k in ("refund", "charge", "charged", "billing", "plan")
    )

    if not response_text.strip():
        return {
            "grounding_status": "unsupported",
            "grounded": False,
            "citation_validity": cit,
            "factual_grounding": {
                "passed": False,
                "reasons": ["Empty response (generation failed or produced no text)."],
            },
            "eligibility_assessment": assess_refund_ticket(query) if is_refund_query else None,
        }

    norm_resp = normalize_hyphens(response_text).lower()
    reasons: list[str] = []

    if cit["invalid_cited_ids"]:
        reasons.append(f"Cited unknown policy IDs: {cit['invalid_cited_ids']}")
    if not cit["cited_ids"]:
        reasons.append("Missing valid policy citation.")

    assessment: dict[str, Any] | None = None
    if is_refund_query:
        assessment = assess_refund_ticket(query)
        outcome = assessment["deterministic_outcome"]
        claims_eligible = bool(
            re.search(
                r"\b(are eligible|is eligible|qualify|qualifies|entitled to a (?:full |prorated )?refund|can get a (?:full |prorated )?refund|will receive a refund)\b",
                norm_resp,
            )
        ) and not bool(
            re.search(
                r"\b(not eligible|ineligible|does not qualify|cannot receive|not covered)\b",
                norm_resp,
            )
        )
        claims_ineligible = bool(
            re.search(
                r"\b(not eligible|ineligible|does not qualify|cannot receive a refund)\b", norm_resp
            )
        )
        asks_clarification = bool(
            re.search(
                r"\b(clarify|clarification|confirm|please provide|need to know|cannot determine|missing|recurring|initial purchase|does not cover|not covered|contradict)\b",
                norm_resp,
            )
        )

        if (
            outcome in ("ineligible", "not_covered_by_policy", "clarification_required")
            and claims_eligible
        ):
            reasons.append(
                f"Response claims refund eligibility, but deterministic check is '{outcome}'."
            )
        if outcome == "not_covered_by_policy" and not re.search(
            r"\b(not covered|does not cover|cannot confirm|billing dispute|clarif)\b", norm_resp
        ):
            reasons.append(
                "Duplicate-charge request is not covered by POL-REFUND-01; response must not assume refund eligibility."
            )
        if outcome == "clarification_required" and not asks_clarification:
            reasons.append(
                f"Missing or contradictory facts ({assessment['missing_fields'] or assessment['contradictions']}); response must request clarification."
            )
        if outcome == "eligible" and claims_ineligible:
            reasons.append("Response states ineligible, but deterministic check is 'eligible'.")

    # Determine explicit 4-way grounding_status
    has_factual_error = any(
        "claims refund eligibility" in r
        or "must not assume" in r
        or "states ineligible" in r
        or "unknown policy IDs" in r
        for r in reasons
    )
    needs_clarification = any("request clarification" in r for r in reasons)

    if has_factual_error:
        grounding_status = "unsupported"
    elif needs_clarification:
        grounding_status = "clarification_required"
    elif reasons:
        grounding_status = "partially_supported" if cit["cited_ids"] else "unsupported"
    else:
        grounding_status = "supported"

    return {
        "grounding_status": grounding_status,
        "grounded": grounding_status == "supported",
        "citation_validity": cit,
        "factual_grounding": {
            "passed": grounding_status == "supported",
            "reasons": reasons,
        },
        "eligibility_assessment": assessment,
    }


def validate_research_response(
    *,
    response_text: str,
    retrieved_docs: list[dict[str, str]],
) -> dict[str, Any]:
    """Validate research response citations (with Unicode hyphen normalization) and coverage."""
    doc_ids = [d["id"] for d in retrieved_docs]
    cit = validate_citations(response_text, doc_ids)
    coverage = round(len(cit["cited_ids"]) / len(doc_ids), 2) if doc_ids else 0.0

    if not response_text.strip():
        status = "unsupported"
        reasons = ["Empty response."]
    elif cit["invalid_cited_ids"]:
        status = "unsupported"
        reasons = [f"Cited unknown document IDs: {cit['invalid_cited_ids']}"]
    elif not cit["cited_ids"]:
        status = "unsupported"
        reasons = ["No valid knowledge-base citations included."]
    elif len(cit["cited_ids"]) < len(doc_ids):
        status = "partially_supported"
        reasons = ["Only a subset of retrieved documents was cited."]
    else:
        status = "supported"
        reasons = []

    return {
        "grounding_status": status,
        "grounded": status == "supported",
        "cited_docs": cit["cited_ids"],
        "invalid_cited_docs": cit["invalid_cited_ids"],
        "retrieved_docs": doc_ids,
        "citation_coverage": coverage,
        "reasons": reasons,
    }
