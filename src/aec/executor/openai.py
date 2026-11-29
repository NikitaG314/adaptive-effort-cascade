import asyncio
import json
import os
import time
from typing import Any

from openai import AsyncOpenAI

from aec.cost import compute_cost_usd
from aec.executor.mock import estimate_planned_call
from aec.executor.retry import (
    ESCALATE_PARAMETERS_SCHEMA,
    ESCALATE_TOOL_DESCRIPTION,
    call_with_retry,
    ensure_request_params_verified,
)
from aec.models import Attempt, Context, LevelConfig, PlannedCall, Task, Usage


def parse_openai_usage(raw_usage: Any) -> Usage:
    """Parse OpenAI ChatCompletion.usage into Usage (prompt_tokens includes cached_tokens)."""
    prompt_total = int(getattr(raw_usage, "prompt_tokens", 0) or 0)
    p_details = getattr(raw_usage, "prompt_tokens_details", None)
    cache_read = int(getattr(p_details, "cached_tokens", 0) or 0) if p_details else 0
    uncached_in = max(0, prompt_total - cache_read)

    comp_total = int(getattr(raw_usage, "completion_tokens", 0) or 0)
    c_details = getattr(raw_usage, "completion_tokens_details", None)
    thinking = int(getattr(c_details, "reasoning_tokens", 0) or 0) if c_details else 0

    return Usage(
        tokens_in=uncached_in,
        tokens_out=comp_total,
        tokens_thinking=thinking,
        cache_read=cache_read,
        cache_write=0,
    )


class OpenAIExecutor:
    """Executor backed by AsyncOpenAI (supports OpenAI, OpenRouter, Groq, and compatible APIs)."""

    def __init__(
        self,
        *,
        client: Any | None = None,
        base_url: str | None = None,
        api_key_env: str = "OPENAI_API_KEY",
        concurrency: int = 8,
        max_retries: int = 8,
    ) -> None:
        self._client = client
        self._base_url = base_url
        self._api_key_env = api_key_env
        self._semaphore = asyncio.Semaphore(concurrency)
        self._max_retries = max_retries

    def _get_client(self) -> Any:
        if self._client is None:
            resolved_base = self._base_url or os.environ.get("OPENAI_BASE_URL")
            api_key = os.environ.get(self._api_key_env)
            kwargs: dict[str, Any] = {}
            if resolved_base:
                kwargs["base_url"] = resolved_base
            if api_key:
                kwargs["api_key"] = api_key
            self._client = AsyncOpenAI(**kwargs)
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
            "max_completion_tokens": level.max_output_tokens,
            "messages": [
                {"role": "system", "content": context.system_prompt},
                {"role": "user", "content": user_content},
            ],
            **params,
        }
        if level.temperature is not None:
            kwargs["temperature"] = level.temperature
        if context.enable_escalate_tool:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": "escalate",
                        "description": ESCALATE_TOOL_DESCRIPTION,
                        "parameters": ESCALATE_PARAMETERS_SCHEMA,
                    },
                }
            ]

        client = self._get_client()
        call_latency_ms = 0

        async def _invoke() -> Any:
            nonlocal call_latency_ms
            t0 = time.monotonic()
            out = await client.chat.completions.create(**kwargs)
            call_latency_ms = int((time.monotonic() - t0) * 1000)
            return out

        resp = await call_with_retry(
            _invoke,
            semaphore=self._semaphore,
            max_retries=self._max_retries,
        )
        latency_ms = call_latency_ms

        choice = resp.choices[0]
        output = (getattr(choice.message, "content", None) or "").strip()
        esc_called = False
        esc_reason: str | None = None
        esc_req_lvl: str | None = None
        for tc in getattr(choice.message, "tool_calls", None) or []:
            fn = getattr(tc, "function", None)
            if getattr(fn, "name", None) == "escalate":
                esc_called = True
                raw_args = getattr(fn, "arguments", "{}") or "{}"
                try:
                    parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    parsed = {}
                if isinstance(parsed, dict):
                    r = parsed.get("reason")
                    lvl = parsed.get("required_level")
                    esc_reason = str(r) if r is not None else None
                    esc_req_lvl = str(lvl) if lvl is not None else None

        usage = parse_openai_usage(resp.usage)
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
