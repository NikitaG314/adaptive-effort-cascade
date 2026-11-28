from aec.models import Action, State
from aec.policy.cascade import format_feedback, is_blocked_failure


class CascadeScaffoldPolicy:
    """P4: at each level, retry with feedback, then best-of-N, then escalate."""

    def __init__(
        self,
        ladder: list[str],
        *,
        max_escalations: int,
        retries_with_feedback: int = 1,
        best_of_n: int = 3,
    ) -> None:
        if not ladder:
            raise ValueError("CascadeScaffoldPolicy ladder must not be empty.")
        self._ladder = list(ladder)
        self._max_escalations = max_escalations
        self._retries_with_feedback = retries_with_feedback
        self._best_of_n = best_of_n

    def next(self, state: State) -> Action:
        last_vr = state.verifier_results[-1]
        last_attempt = state.attempts[-1]

        if is_blocked_failure(state.task, last_vr):
            return Action(kind="stop", reason="blocked")

        # Count consecutive attempts already made at the current level.
        at_level = 0
        for att in reversed(state.attempts):
            if att.level_id == state.level_id:
                at_level += 1
            else:
                break

        fb = format_feedback(last_attempt.output, last_vr)
        if at_level < 1 + self._retries_with_feedback:
            return Action(
                kind="retry",
                level_id=state.level_id,
                feedback=fb,
                reason=f"retry_with_feedback_{last_vr.signal}",
            )

        if self._best_of_n > 1 and at_level == 1 + self._retries_with_feedback:
            return Action(
                kind="best_of_n",
                level_id=state.level_id,
                n=self._best_of_n,
                feedback=fb,
                reason=f"best_of_{self._best_of_n}",
            )

        if state.escalations >= self._max_escalations:
            return Action(kind="stop", reason="max_escalations")
        if state.level_id not in self._ladder:
            return Action(kind="stop", reason="level_not_in_ladder")
        idx = self._ladder.index(state.level_id)
        if idx + 1 >= len(self._ladder):
            return Action(kind="stop", reason="top_level_failed")

        return Action(
            kind="escalate",
            level_id=self._ladder[idx + 1],
            feedback=fb,
            reason=f"scaffold_exhausted_{last_vr.signal}",
        )
