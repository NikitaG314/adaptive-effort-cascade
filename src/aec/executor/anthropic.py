import asyncio
import time
from typing import Any

from anthropic import AsyncAnthropic

from aec.cost import compute_cost_usd
from aec.executor.mock import estimate_planned_call
from aec.executor.retry import (
    ESCALATE_PARAMETERS_SCHEMA,
    ESCALATE_TOOL_DESCRIPTION,
    call_with_retry,
    ensure_request_params_verified,
)
from aec.models import Attempt, Context, LevelConfig, PlannedCall, Task, Usage


def parse_anthropic_usage(raw_usage: Any) -> Usage:
    """Parse Anthropic Message.usage into Usage (output_tokens already includes thinking)."""
    details = getattr(raw_usage, "output_tokens_details", None)
    thinking = int(getattr(details, "reasoning_tokens", 0) or 0) if details else 0
    return Usage(
        tokens_in=int(getattr(raw_usage, "input_tokens", 0) or 0),
        tokens_out=int(getattr(raw_usage, "output_tokens", 0) or 0),
        tokens_thinking=thinking,
        cache_read=int(getattr(raw_usage, "cache_read_input_tokens", 0) or 0),
        cache_write=int(getattr(raw_usage, "cache_creation_input_tokens", 0) or 0),
    )


class AnthropicExecutor:
    """Executor backed by the official AsyncAnthropic SDK."""

    def __init__(
        self,
        *,
        client: Any | None = None,
        concurrency: int = 8,
        max_retries: int = 6,
    ) -> None:
        self._client = client
        self._semaphore = asyncio.Semaphore(concurrency)
        self._max_retries = max_retries

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = AsyncAnthropic()
        return self._client

    def estimate(self, task: Task, level: LevelConfig, context: Context) -> PlannedCall:
        return estimate_planned_call(level, context, thinking_billed_separately=False)

    async def aclose(self) -> None:
        if self._client is not None and hasattr(self._client, "close"):
            await self._client.close()
            self._client = None

    async def run(
        self,
        task: Task,
        level: LevelConfig,
        context: Context,
        *,
        step: int = 0,
    ) -> Attempt:
        params = ensure_request_params_verified(level)
        user_content = context.task_prompt
        if context.feedback_block:
            user_content = f"{user_content}\n\n{context.feedback_block}"

        kwargs: dict[str, Any] = {
            "model": level.model,
            "max_tokens": level.max_output_tokens,
            "system": context.system_prompt,
            "messages": [{"role": "user", "content": user_content}],
            **params,
        }
        if level.temperature is not None:
            kwargs["temperature"] = level.temperature
        if context.enable_escalate_tool:
            kwargs["tools"] = [
                {
                    "name": "escalate",
                    "description": ESCALATE_TOOL_DESCRIPTION,
                    "input_schema": ESCALATE_PARAMETERS_SCHEMA,
                }
            ]

        client = self._get_client()
        call_latency_ms = 0

        async def _invoke() -> Any:
            nonlocal call_latency_ms
            t0 = time.monotonic()
            out = await client.messages.create(**kwargs)
            call_latency_ms = int((time.monotonic() - t0) * 1000)
            return out

        resp = await call_with_retry(
            _invoke,
            semaphore=self._semaphore,
            max_retries=self._max_retries,
        )
        latency_ms = call_latency_ms

        text_parts: list[str] = []
        esc_called = False
        esc_reason: str | None = None
        esc_req_lvl: str | None = None
        for block in getattr(resp, "content", []):
            btype = getattr(block, "type", None)
            if btype == "text":
                txt = getattr(block, "text", "")
                if txt:
                    text_parts.append(txt)
            elif btype == "tool_use" and getattr(block, "name", None) == "escalate":
                esc_called = True
                inp = getattr(block, "input", {})
                if isinstance(inp, dict):
                    raw_reason = inp.get("reason")
                    raw_lvl = inp.get("required_level")
                    esc_reason = str(raw_reason) if raw_reason is not None else None
                    esc_req_lvl = str(raw_lvl) if raw_lvl is not None else None

        output = "\n".join(text_parts).strip()
        usage = parse_anthropic_usage(resp.usage)
        cost_usd = compute_cost_usd(usage, level, thinking_billed_separately=False)
        return Attempt(
            step=step,
            level_id=level.id,
            output=output,
            usage=usage,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            escalate_tool_called=esc_called,
            escalate_reason=esc_reason,
            escalate_required_level=esc_req_lvl,
        )
