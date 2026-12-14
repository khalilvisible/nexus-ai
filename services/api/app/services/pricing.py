"""Pricing classification (§6) -- honest by construction.

Rules:
- A local provider is ``local_free`` (no provider API charge).
- Prices are only trusted when a provider/config source actually reports
  them (e.g. OpenRouter's ``/models`` payload carries per-token pricing,
  stored in ``ModelRecord.metadata_``). Zero-and-zero from such a source
  means ``free_hosted``; positive means ``paid``.
- Anything else is ``unknown`` with ``None`` prices. Missing pricing is
  NEVER classified as free, and free tiers are never assumed unlimited:
  limits are carried through only when a source states them.
"""

from __future__ import annotations

from typing import Any

CATEGORIES = {
    "local_free",
    "free_hosted",
    "free_api_tier",
    "promotional_credit",
    "paid",
    "unknown",
    "restricted",
}


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract_prices(metadata: dict[str, Any]) -> tuple[float | None, float | None, str]:
    """Return (price_in_per_token, price_out_per_token, source)."""
    if not isinstance(metadata, dict):
        return None, None, ""
    pricing = metadata.get("pricing")
    if isinstance(pricing, dict):
        price_in = _to_float(pricing.get("prompt") or pricing.get("input") or pricing.get("input_per_token"))
        price_out = _to_float(pricing.get("completion") or pricing.get("output") or pricing.get("output_per_token"))
        if price_in is not None or price_out is not None:
            return price_in, price_out, str(pricing.get("source") or "provider metadata")
    # Flat OpenRouter-style fields sometimes copied onto the record.
    price_in = _to_float(metadata.get("price_per_input_token"))
    price_out = _to_float(metadata.get("price_per_output_token"))
    if price_in is not None or price_out is not None:
        return price_in, price_out, "provider metadata"
    return None, None, ""


def classify_pricing(
    *,
    is_local: bool,
    metadata: dict[str, Any] | None = None,
    available: bool = True,
) -> dict[str, Any]:
    """Classify one model's pricing. Output is JSON-ready for the API/UI."""
    metadata = metadata or {}
    base: dict[str, Any] = {
        "currency": "USD",
        "price_per_input_token": None,
        "price_per_output_token": None,
        "free_tier_limits": None,
        "request_limits": None,
        "pricing_source": None,
        "pricing_confidence": "none",
        "last_verified_at": None,
        "conditions": None,
        "expires_at": None,
    }
    if not available:
        return {**base, "category": "restricted", "pricing_confidence": "low"}
    if is_local:
        return {
            **base,
            "category": "local_free",
            "price_per_input_token": 0.0,
            "price_per_output_token": 0.0,
            "pricing_source": "local provider (no API charge)",
            "pricing_confidence": "high",
        }

    price_in, price_out, source = _extract_prices(metadata)
    limits = metadata.get("free_tier_limits") or metadata.get("rate_limits")
    if price_in is None and price_out is None:
        # No trustworthy price data: unknown, never "free".
        return {
            **base,
            "category": "unknown",
            "pricing_source": None,
            "free_tier_limits": limits,
        }
    total = (price_in or 0.0) + (price_out or 0.0)
    if total == 0.0:
        # Explicit zero pricing from the provider counts as free hosted
        # only when the source also states limits or terms; a bare zero
        # with no conditions is still free-hosted but low-ish confidence
        # if limits are unknown (never claim "unlimited").
        category = "free_api_tier" if limits else "free_hosted"
        confidence = "high" if limits else "medium"
    else:
        category = "paid"
        confidence = "high"
    return {
        **base,
        "category": category,
        "price_per_input_token": price_in,
        "price_per_output_token": price_out,
        "free_tier_limits": limits,
        "request_limits": metadata.get("request_limits"),
        "pricing_source": source or "provider metadata",
        "pricing_confidence": confidence,
        "conditions": metadata.get("pricing_conditions"),
        "expires_at": metadata.get("pricing_expires_at"),
    }


def estimate_cost(
    pricing: dict[str, Any], input_tokens: int, output_tokens: int
) -> float | None:
    """Estimated USD cost, or None when pricing is unknown (never guessed)."""
    if pricing.get("category") == "local_free":
        return 0.0
    price_in = pricing.get("price_per_input_token")
    price_out = pricing.get("price_per_output_token")
    if price_in is None and price_out is None:
        return None
    return round((price_in or 0.0) * input_tokens + (price_out or 0.0) * output_tokens, 8)


def pricing_for_record(record: Any) -> dict[str, Any]:
    """Classification for a ModelRecord (provider relationship may be lazy)."""
    provider = getattr(record, "provider", None)
    return classify_pricing(
        is_local=bool(provider and provider.is_local),
        metadata=getattr(record, "metadata_", None) or {},
        available=bool(getattr(record, "available", True)),
    )
