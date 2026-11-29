from aec.models import Action, State
from aec.policy.cascade import format_feedback, is_blocked_failure


class SelfEscalatePolicy:
    """P3 / P3b: cascade with optional model self-escalation tool signal."""

    def __init__(
        self,
        ladder: list[str],
        *,
        max_escalations: int,
        verifier_required: bool = True,
    ) -> None:
        if not ladder:
            raise ValueError("SelfEscalatePolicy ladder must not be empty.")
        self._ladder = list(ladder)
        self._max_escalations = max_escalations
        self._verifier_required = verifier_required

    def _target_level(self, idx: int, requested: str | None) -> str:
        if requested and requested in self._ladder:
            req_idx = self._ladder.index(requested)
            if req_idx > idx:
                return self._ladder[req_idx]
        return self._ladder[idx + 1]

    def next(self, state: State) -> Action:
        last_vr = state.verifier_results[-1]
        last_attempt = state.attempts[-1]

        if is_blocked_failure(state.task, last_vr):
            return Action(kind="stop", reason="blocked")

        if not self._verifier_required:
            # S5b: no verifier signal; tool call is the only escalation trigger.
            if not last_attempt.escalate_tool_called:
                return Action(kind="stop", reason="self_escalate_not_requested")
            if state.escalations >= self._max_escalations:
                return Action(kind="stop", reason="max_escalations")
            if state.level_id not in self._ladder:
                return Action(kind="stop", reason="level_not_in_ladder")
            idx = self._ladder.index(state.level_id)
            if idx + 1 >= len(self._ladder):
                return Action(kind="stop", reason="top_level_failed")
            return Action(
                kind="escalate",
                level_id=self._target_level(idx, last_attempt.escalate_required_level),
                feedback=None,
                reason=f"self_escalate:{last_attempt.escalate_reason or 'tool'}",
            )

        # S5: verifier failed; tool call is logged as an additional signal.
        if state.escalations >= self._max_escalations:
            return Action(kind="stop", reason="max_escalations")
        if state.level_id not in self._ladder:
            return Action(kind="stop", reason="level_not_in_ladder")
        idx = self._ladder.index(state.level_id)
        if idx + 1 >= len(self._ladder):
            return Action(kind="stop", reason="top_level_failed")

        suffix = "+self_escalate" if last_attempt.escalate_tool_called else ""
        return Action(
            kind="escalate",
            level_id=self._target_level(idx, last_attempt.escalate_required_level),
            feedback=format_feedback(last_attempt.output, last_vr),
            reason=f"verifier_{last_vr.signal}{suffix}",
        )
