from aec.models import Action, State, Task, VerifierResult


def is_blocked_failure(task: Task, verifier_result: VerifierResult) -> bool:
    """Return True when failure is caused by missing data/schema/tools rather than compute."""
    if not task.schema_text.strip():
        return True
    detail_lower = verifier_result.detail.lower()
    return (
        verifier_result.detail.startswith("BLOCKED:") or "unable to open database" in detail_lower
    )


def format_feedback(output: str, verifier_result: VerifierResult) -> str:
    return (
        f"Previous attempt SQL:\n{output}\n"
        f"Verifier failure ({verifier_result.signal}): {verifier_result.detail}"
    )


class FixedPolicy:
    """P0 / P1: single attempt at routed level, never escalates."""

    def next(self, state: State) -> Action:
        if state.verifier_results and is_blocked_failure(state.task, state.verifier_results[-1]):
            return Action(kind="stop", reason="blocked")
        return Action(kind="stop", reason="fixed_policy")


class CascadePolicy:
    """P2 / P2b: escalates up the configured ladder on verifier failure."""

    def __init__(self, ladder: list[str], *, max_escalations: int) -> None:
        if not ladder:
            raise ValueError("Cascade ladder must not be empty.")
        self._ladder = list(ladder)
        self._max_escalations = max_escalations

    def next(self, state: State) -> Action:
        last_vr = state.verifier_results[-1]
        last_attempt = state.attempts[-1]

        if is_blocked_failure(state.task, last_vr):
            return Action(kind="stop", reason="blocked")

        if state.escalations >= self._max_escalations:
            return Action(kind="stop", reason="max_escalations")

        try:
            idx = self._ladder.index(state.level_id)
        except ValueError:
            return Action(kind="stop", reason="level_not_in_ladder")

        if idx + 1 >= len(self._ladder):
            return Action(kind="stop", reason="top_level_failed")

        next_level = self._ladder[idx + 1]
        return Action(
            kind="escalate",
            level_id=next_level,
            feedback=format_feedback(last_attempt.output, last_vr),
            reason=f"verifier_{last_vr.signal}",
        )
