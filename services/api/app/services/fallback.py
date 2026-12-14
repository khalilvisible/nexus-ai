"""Fallback engine (§9): bounded retries, circuit breaker, honest billing.

Design rules enforced here:

- Only transient failures retry/fall back (network, timeout, 429, 5xx,
  model unavailable). Authentication, invalid-request and content-policy
  errorsabort immediately -- retrying them elsewhere cannot help and
  would only hide real problems.
- A timeout/5xx request may already have been processed (and billed) by
  the provider. Such attempts are classified ``billable_ambiguous``;
  callers must not silently duplicate them on another paid model unless
  an idempotency key is supported or the user policy explicitly allows
  it. Local/free attempts are always safe to retry.
- Streams only fall back before the first token was emitted; partial
  output is never silently concatenated with another model's generation.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

import httpx

T = TypeVar("T")

# Ledger statuses (shared vocabulary with the usage ledger, §9/§14)
STATUS_NOT_TRANSMITTED = "not_transmitted"
STATUS_REJECTED = "rejected_before_processing"
STATUS_PROCESSING = "processing"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED_FREE = "failed_zero_usage"
STATUS_FAILED_POSSIBLE_BILLING = "failed_possible_billing"
STATUS_FAILED_BILLING_UNKNOWN = "failed_billing_unknown"


class PartialStreamError(RuntimeError):
    """A stream failed after emitting output; fallback would corrupt it."""


class CircuitOpenError(RuntimeError):
    """Provider circuit breaker is open (cooling down after failures)."""


@dataclass
class ErrorClassification:
    category: str  # network|timeout|rate_limited|provider_5xx|auth|invalid_request|model_unavailable|unknown
    retryable: bool
    billable_ambiguous: bool
    # Ledger status to record for this failed attempt.
    ledger_status: str
    retry_after_seconds: float | None = None


def classify_error(exc: BaseException) -> ErrorClassification:
    # Explicit classification attached by adapters/gateway wins.
    attached = getattr(exc, "classification", None)
    if isinstance(attached, ErrorClassification):
        return attached

    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return ErrorClassification("timeout", True, True, STATUS_FAILED_POSSIBLE_BILLING)
    if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
        # Never reached the provider: nothing was transmitted or billed.
        return ErrorClassification("network", True, False, STATUS_NOT_TRANSMITTED)
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return _classify_status(status, _retry_after(exc.response))
    if isinstance(exc, httpx.HTTPError):
        return ErrorClassification("network", True, True, STATUS_FAILED_BILLING_UNKNOWN)

    text = str(exc).lower()
    # ProviderError messages from adapters embed upstream status codes.
    for code in (429, 500, 502, 503, 504, 401, 403, 400, 404, 422):
        if f" {code}" in text or f"({code}" in text or text.startswith(str(code)):
            return _classify_status(code, None, text)
    if "timed out" in text or "timeout" in text:
        return ErrorClassification("timeout", True, True, STATUS_FAILED_POSSIBLE_BILLING)
    if "connect" in text or "connection" in text or "name resolution" in text:
        return ErrorClassification("network", True, False, STATUS_NOT_TRANSMITTED)
    if "unauthorized" in text or "api key" in text or "authentication" in text:
        return ErrorClassification("auth", False, False, STATUS_REJECTED)
    if "not found" in text and "model" in text:
        return ErrorClassification("model_unavailable", True, False, STATUS_REJECTED)
    if "content" in text and ("policy" in text or "blocked" in text or "refused" in text):
        return ErrorClassification("invalid_request", False, False, STATUS_REJECTED)
    return ErrorClassification("unknown", False, True, STATUS_FAILED_BILLING_UNKNOWN)


def _classify_status(status: int, retry_after: float | None, _text: str = "") -> ErrorClassification:
    if status == 429:
        return ErrorClassification("rate_limited", True, False, STATUS_REJECTED, retry_after)
    if status in (401, 403):
        return ErrorClassification("auth", False, False, STATUS_REJECTED)
    if status in (400, 422):
        return ErrorClassification("invalid_request", False, False, STATUS_REJECTED)
    if status == 404:
        return ErrorClassification("model_unavailable", True, False, STATUS_REJECTED)
    if 500 <= status < 600:
        return ErrorClassification("provider_5xx", True, True, STATUS_FAILED_POSSIBLE_BILLING)
    return ErrorClassification("unknown", False, True, STATUS_FAILED_BILLING_UNKNOWN)


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        return None  # HTTP-date form: rely on our own backoff instead


@dataclass
class CircuitBreaker:
    """Per-provider breaker: opens after repeated infrastructure failures."""

    failure_threshold: int = 3
    cooldown_seconds: float = 60.0
    failures: int = 0
    open_until: float = 0.0
    _clock: Callable[[], float] = field(default=time.monotonic, repr=False)

    def allow(self) -> bool:
        return self._clock() >= self.open_until

    def record_success(self) -> None:
        self.failures = 0
        self.open_until = 0.0

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.failure_threshold:
            self.open_until = self._clock() + self.cooldown_seconds

    def state(self) -> dict[str, Any]:
        return {
            "open": not self.allow(),
            "failures": self.failures,
            "cooldown_seconds": self.cooldown_seconds,
            "retry_at": self.open_until if self.open_until else None,
        }


class CircuitBreakers:
    """Registry of breakers keyed by provider id (process-local by design:
    a local desktop app has exactly one backend process)."""

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 60.0) -> None:
        self._threshold = failure_threshold
        self._cooldown = cooldown_seconds
        self._breakers: dict[str, CircuitBreaker] = {}

    def get(self, key: str) -> CircuitBreaker:
        breaker = self._breakers.get(key)
        if breaker is None:
            breaker = CircuitBreaker(self._threshold, self._cooldown)
            self._breakers[key] = breaker
        return breaker

    def allow(self, key: str) -> bool:
        return self.get(key).allow()

    def record_success(self, key: str) -> None:
        self.get(key).record_success()

    def record_failure(self, key: str) -> None:
        self.get(key).record_failure()

    def snapshot(self) -> dict[str, Any]:
        return {key: breaker.state() for key, breaker in self._breakers.items()}


# Process-wide registry used by the gateway.
circuit_breakers = CircuitBreakers()


def backoff_delay(
    attempt: int,
    *,
    base: float = 0.5,
    cap: float = 30.0,
    retry_after: float | None = None,
    jitter: float = 0.25,
    _random: Callable[[], float] = random.random,
) -> float:
    """Exponential backoff with jitter; honors server Retry-After."""
    if retry_after is not None:
        return min(max(retry_after, 0.0), cap)
    delay = min(cap, base * (2 ** max(0, attempt - 1)))
    return delay * (1.0 - jitter + 2 * jitter * _random())


async def stream_with_fallback(
    factories: list[Callable[[], AsyncIterator[str]]],
) -> AsyncIterator[str]:
    """Yield a stream, falling back to the next factory only when the
    current stream fails *before emitting anything*.

    Once any chunk has been yielded to the consumer, a failure raises
    PartialStreamError instead of silently restarting with an unrelated
    generation concatenated onto the partial output.
    """
    last_error: BaseException | None = None
    for factory in factories:
        emitted = False
        try:
            async for chunk in factory():
                emitted = True
                yield chunk
            return
        except Exception as exc:  # noqa: BLE001 - classified by the caller
            if emitted:
                raise PartialStreamError(
                    f"stream failed after emitting output: {exc}"
                ) from exc
            last_error = exc
            continue
    if last_error is not None:
        raise last_error
    raise RuntimeError("no stream factories configured")
