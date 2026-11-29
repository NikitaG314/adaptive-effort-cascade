from aec.models import Action, State, Task, VerifierResult

_BLOCKED_MARKERS = (
    "unable to open database",
    "permission denied",
    "authorization denied",
    "access denied",
    "missing tool",
)


def is_blocked_failure(task: Task, verifier_result: VerifierResult) -> bool:
    """Return True when failure is caused by missing data/schema/permissions rather than compute."""
    if not task.schema_text.strip():
        return True
    if verifier_result.detail.startswith("BLOCKED:"):
        return True
    detail_lower = verifier_result.detail.lower()
    return any(marker in detail_lower for marker in _BLOCKED_MARKERS)


def sanitize_verifier_detail(detail: str, *, max_len: int = 240) -> str:
    """Strip control characters and bound verifier detail length against prompt injection."""
    cleaned = " ".join("".join(ch if ch.isprintable() else " " for ch in detail).split())
    return cleaned[:max_len]


def format_feedback(output: str, verifier_result: VerifierResult) -> str:
    safe_detail = sanitize_verifier_detail(verifier_result.detail)
    return (
        f"Previous attempt SQL:\n{output}\n"
        f"Verifier failure ({verifier_result.signal}): {safe_detail}"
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
