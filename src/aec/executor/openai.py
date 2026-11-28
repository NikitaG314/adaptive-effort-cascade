import asyncio
import os
import time
from typing import Any

from openai import AsyncOpenAI

from aec.cost import compute_cost_usd
from aec.executor.mock import estimate_planned_call
from aec.executor.retry import call_with_retry, ensure_request_params_verified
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
    """Executor backed by AsyncOpenAI (supports OpenAI and OpenAI-compatible endpoints)."""

    def __init__(
        self,
        *,
        client: Any | None = None,
        base_url: str | None = None,
        concurrency: int = 8,
        max_retries: int = 3,
    ) -> None:
        self._client = client
        self._base_url = base_url
        self._semaphore = asyncio.Semaphore(concurrency)
        self._max_retries = max_retries

    def _get_client(self) -> Any:
        if self._client is None:
            resolved_base = self._base_url or os.environ.get("OPENAI_BASE_URL")
            self._client = AsyncOpenAI(base_url=resolved_base) if resolved_base else AsyncOpenAI()
        return self._client

    def estimate(self, task: Task, level: LevelConfig, context: Context) -> PlannedCall:
        return estimate_planned_call(level, context, thinking_billed_separately=False)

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

        client = self._get_client()
        t0 = time.monotonic()
        resp = await call_with_retry(
            lambda: client.chat.completions.create(**kwargs),
            semaphore=self._semaphore,
            max_retries=self._max_retries,
        )
        latency_ms = int((time.monotonic() - t0) * 1000)

        choice = resp.choices[0]
        output = (getattr(choice.message, "content", None) or "").strip()
        usage = parse_openai_usage(resp.usage)
        cost_usd = compute_cost_usd(usage, level, thinking_billed_separately=False)
        return Attempt(
            step=step,
            level_id=level.id,
            output=output,
            usage=usage,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )
