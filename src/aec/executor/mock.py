from collections import defaultdict
from dataclasses import dataclass

from aec.cost import compute_cost_usd
from aec.models import Attempt, Context, LevelConfig, PlannedCall, Task, Usage


@dataclass(frozen=True)
class ScriptedResponse:
    output: str
    usage: Usage
    latency_ms: int = 10
    verbalized_confidence: float | None = None
    escalate_tool_called: bool = False
    escalate_reason: str | None = None
    escalate_required_level: str | None = None
    error: Exception | None = None


def estimate_planned_call(
    level: LevelConfig,
    context: Context,
    *,
    thinking_billed_separately: bool = False,
) -> PlannedCall:
    """Estimate upper-bound cost for a planned call from prompt chars and max_output_tokens."""
    prompt_chars = len(context.system_prompt) + len(context.task_prompt)
    if context.feedback_block:
        prompt_chars += len(context.feedback_block)
    est_in = max(1, prompt_chars // 4)
    est_usage = Usage(tokens_in=est_in, tokens_out=level.max_output_tokens)
    max_cost = compute_cost_usd(
        est_usage, level, thinking_billed_separately=thinking_billed_separately
    )
    return PlannedCall(
        level_id=level.id,
        estimated_input_tokens=est_in,
        max_output_tokens=level.max_output_tokens,
        max_cost_usd=max_cost,
    )


class MockExecutor:
    """Offline scriptable Executor for tests and dry runs."""

    def __init__(
        self,
        responses: dict[tuple[str, str], list[ScriptedResponse]] | None = None,
        *,
        default_output: str = "SELECT 1;",
        default_usage: Usage | None = None,
    ) -> None:
        self._responses: dict[tuple[str, str], list[ScriptedResponse]] = defaultdict(list)
        if responses:
            for k, v in responses.items():
                self._responses[k] = list(v)
        self._default_output = default_output
        self._default_usage = default_usage or Usage(tokens_in=100, tokens_out=20)
        self.calls: list[tuple[str, str, int]] = []

    def estimate(self, task: Task, level: LevelConfig, context: Context) -> PlannedCall:
        return estimate_planned_call(level, context)

    async def run(
        self,
        task: Task,
        level: LevelConfig,
        context: Context,
        *,
        step: int = 0,
    ) -> Attempt:
        self.calls.append((task.id, level.id, step))
        queue = self._responses.get((task.id, level.id))
        if queue:
            resp = queue.pop(0)
        else:
            resp = ScriptedResponse(output=self._default_output, usage=self._default_usage)

        if resp.error is not None:
            raise resp.error

        cost_usd = compute_cost_usd(resp.usage, level)
        return Attempt(
            step=step,
            level_id=level.id,
            output=resp.output,
            usage=resp.usage,
            cost_usd=cost_usd,
            latency_ms=resp.latency_ms,
            verbalized_confidence=resp.verbalized_confidence,
            escalate_tool_called=resp.escalate_tool_called,
            escalate_reason=resp.escalate_reason,
            escalate_required_level=resp.escalate_required_level,
        )
