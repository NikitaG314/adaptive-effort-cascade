"""Minimal skeleton for an objective-verifier escalation policy."""

from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class VerifierResult:
    passed: bool
    signal: str
    detail: str
    blocked: bool = False  # Gate 2: missing data/tool -> stop without escalating


@dataclass(frozen=True)
class Action:
    kind: Literal["escalate", "stop"]
    level_id: str | None = None
    feedback: str | None = None
    reason: str = ""


class BudgetController(Protocol):
    def authorize(self, spent_usd: float, escalations: int, planned_max_usd: float) -> bool: ...


class Verifier(Protocol):
    def check(self, task_id: str, output: str) -> VerifierResult: ...


class CascadePolicy:
    def __init__(self, ladder: list[str], *, max_escalations: int) -> None:
        self._ladder = ladder
        self._max_escalations = max_escalations

    def next(self, level_id: str, escalations: int, vr: VerifierResult, last_out: str) -> Action:
        if vr.passed:
            return Action(kind="stop", reason="passed")
        if vr.blocked:
            return Action(kind="stop", reason="blocked")
        if escalations >= self._max_escalations:
            return Action(kind="stop", reason="max_escalations")
        idx = self._ladder.index(level_id)
        if idx + 1 >= len(self._ladder):
            return Action(kind="stop", reason="top_level_failed")
        return Action(
            kind="escalate",
            level_id=self._ladder[idx + 1],
            feedback=f"Previous output:\n{last_out}\nError ({vr.signal}): {vr.detail}",
            reason=f"verifier_{vr.signal}",
        )
