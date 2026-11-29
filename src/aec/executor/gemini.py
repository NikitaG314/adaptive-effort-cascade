import asyncio
import time
from typing import Any

from google import genai
from google.genai import types

from aec.cost import compute_cost_usd
from aec.executor.mock import estimate_planned_call
from aec.executor.retry import (
    ESCALATE_PARAMETERS_SCHEMA,
    ESCALATE_TOOL_DESCRIPTION,
    call_with_retry,
    ensure_request_params_verified,
)
from aec.models import Attempt, Context, LevelConfig, PlannedCall, Task, Usage


def parse_gemini_usage(raw_usage: Any) -> Usage:
    """Parse Gemini usage_metadata into Usage (thoughts_token_count is billed separately)."""
    prompt_total = int(getattr(raw_usage, "prompt_token_count", 0) or 0)
    cache_read = int(getattr(raw_usage, "cached_content_token_count", 0) or 0)
    uncached_in = max(0, prompt_total - cache_read)
    candidates_out = int(getattr(raw_usage, "candidates_token_count", 0) or 0)
    thinking = int(getattr(raw_usage, "thoughts_token_count", 0) or 0)
    return Usage(
        tokens_in=uncached_in,
        tokens_out=candidates_out,
        tokens_thinking=thinking,
        cache_read=cache_read,
        cache_write=0,
    )


class GeminiExecutor:
    """Executor backed by the official google-genai async SDK (GEMINI_API_KEY)."""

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
            self._client = genai.Client()
        return self._client

    def estimate(self, task: Task, level: LevelConfig, context: Context) -> PlannedCall:
        return estimate_planned_call(level, context, thinking_billed_separately=True)

    async def aclose(self) -> None:
        if self._client is not None:
            aio = getattr(self._client, "aio", None)
            if aio is not None and hasattr(aio, "aclose"):
                await aio.aclose()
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

        config_kwargs: dict[str, Any] = {
            "system_instruction": context.system_prompt,
            "max_output_tokens": level.max_output_tokens,
            **params,
        }
        if level.temperature is not None:
            config_kwargs["temperature"] = level.temperature
        if context.enable_escalate_tool:
            config_kwargs["tools"] = [
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name="escalate",
                            description=ESCALATE_TOOL_DESCRIPTION,
                            parameters_json_schema=ESCALATE_PARAMETERS_SCHEMA,
                        )
                    ]
                )
            ]
        config = types.GenerateContentConfig(**config_kwargs)

        client = self._get_client()
        call_latency_ms = 0

        async def _invoke() -> Any:
            nonlocal call_latency_ms
            t0 = time.monotonic()
            out = await client.aio.models.generate_content(
                model=level.model,
                contents=user_content,
                config=config,
            )
            call_latency_ms = int((time.monotonic() - t0) * 1000)
            return out

        resp = await call_with_retry(
            _invoke,
            semaphore=self._semaphore,
            max_retries=self._max_retries,
        )
        latency_ms = call_latency_ms

        output = (getattr(resp, "text", None) or "").strip()
        esc_called = False
        esc_reason: str | None = None
        esc_req_lvl: str | None = None
        for fc in getattr(resp, "function_calls", None) or []:
            if getattr(fc, "name", None) == "escalate":
                esc_called = True
                args = getattr(fc, "args", {})
                if isinstance(args, dict):
                    r = args.get("reason")
                    lvl = args.get("required_level")
                    esc_reason = str(r) if r is not None else None
                    esc_req_lvl = str(lvl) if lvl is not None else None

        usage = parse_gemini_usage(getattr(resp, "usage_metadata", None))
        # Gemini reports thoughts_token_count separately from candidates_token_count.
        cost_usd = compute_cost_usd(usage, level, thinking_billed_separately=True)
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
