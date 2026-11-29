import asyncio
import re
from collections.abc import Awaitable, Callable
from typing import Any

from aec.models import LevelConfig

ESCALATE_TOOL_DESCRIPTION = (
    "Request escalation to a stronger model/effort tier when uncertain or unable to solve."
)
ESCALATE_PARAMETERS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "reason": {"type": "string", "description": "Brief reason escalation is needed."},
        "required_level": {
            "type": "string",
            "description": "Optional target level ID (e.g. L1, L2, L3).",
        },
    },
    "required": ["reason"],
}


def _contains_todo_verify(val: Any) -> bool:
    if val == "TODO_VERIFY":
        return True
    if isinstance(val, dict):
        return any(_contains_todo_verify(v) for v in val.values())
    if isinstance(val, list | tuple):
        return any(_contains_todo_verify(v) for v in val)
    return False


def ensure_request_params_verified(level: LevelConfig) -> dict[str, Any]:
    """Ensure no TODO_VERIFY remains anywhere in request_params before calling a real provider."""
    if _contains_todo_verify(level.request_params):
        raise ValueError(f"Level {level.id} has unverified 'TODO_VERIFY' in request_params.")
    return dict(level.request_params)


def is_retryable_status(exc: Exception) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    for attr in ("status_code", "code"):
        status = getattr(exc, attr, None)
        if isinstance(status, int) and (status == 429 or 500 <= status < 600):
            return True
    name = exc.__class__.__name__
    return name in {
        "RateLimitError",
        "InternalServerError",
        "APIConnectionError",
        "APITimeoutError",
        "ConnectError",
        "ReadTimeout",
    }


def parse_retry_after_s(exc: Exception, *, cap_s: float = 620.0) -> float | None:
    """Extract server-requested Retry-After / retryDelay seconds from 429 errors."""
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None)
    if headers is not None and hasattr(headers, "get"):
        raw_hdr = headers.get("retry-after") or headers.get("Retry-After")
        if raw_hdr is not None:
            try:
                return min(cap_s, max(0.0, float(raw_hdr)))
            except (TypeError, ValueError):
                pass
    msg = str(exc)
    m_ms = re.search(r"(?:retry|try again) in (\d+(?:\.\d+)?)ms", msg, flags=re.IGNORECASE)
    if m_ms:
        return min(cap_s, max(0.0, float(m_ms.group(1)) / 1000.0))
    m_min = re.search(r"(?:retry|try again) in (\d+)m(\d+(?:\.\d+)?)s", msg, flags=re.IGNORECASE)
    if m_min:
        total_s = int(m_min.group(1)) * 60.0 + float(m_min.group(2))
        return min(cap_s, max(0.0, total_s))
    for pat in (
        r"(?:retry|try again) in (\d+(?:\.\d+)?)s",
        r"retryDelay['\"]:\s*['\"](\d+(?:\.\d+)?)s['\"]",
    ):
        m = re.search(pat, msg, flags=re.IGNORECASE)
        if m:
            return min(cap_s, max(0.0, float(m.group(1))))
    return None


async def call_with_retry[T](
    fn: Callable[[], Awaitable[T]],
    *,
    semaphore: asyncio.Semaphore,
    max_retries: int = 8,
    base_delay_s: float = 0.5,
) -> T:
    """Run an async provider call under a concurrency semaphore, releasing slot during backoff."""
    for attempt in range(max_retries + 1):
        try:
            async with semaphore:
                return await fn()
        except Exception as exc:
            if attempt >= max_retries or not is_retryable_status(exc):
                raise
            delay = base_delay_s * (2**attempt)
            hint = parse_retry_after_s(exc)
            if hint is not None:
                delay = max(delay, hint + 1.5)
            await asyncio.sleep(delay)
    raise RuntimeError("Unreachable retry state")
