import asyncio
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


async def call_with_retry[T](
    fn: Callable[[], Awaitable[T]],
    *,
    semaphore: asyncio.Semaphore,
    max_retries: int = 3,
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
            await asyncio.sleep(base_delay_s * (2**attempt))
    raise RuntimeError("Unreachable retry state")
