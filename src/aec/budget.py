from collections.abc import Iterator
from contextlib import contextmanager
from typing import Protocol

from aec.config import BudgetConfig
from aec.models import PlannedCall, State


class BudgetController(Protocol):
    def authorize(self, state: State, planned: PlannedCall) -> bool: ...
    def record(self, cost_usd: float) -> None: ...


class StrictBudgetController:
    """Enforces per-task and per-run budget caps (including in-flight holds) before calls."""

    def __init__(self, config: BudgetConfig, *, initial_spent_usd: float = 0.0) -> None:
        if config.max_total_usd == "TODO_SET" or config.max_usd_per_task == "TODO_SET":
            raise ValueError("Budget limits max_total_usd and max_usd_per_task must be numeric.")
        self._max_total_usd = float(config.max_total_usd)
        self._max_usd_per_task = float(config.max_usd_per_task)
        self._max_escalations = config.max_escalations
        self._max_attempts_per_task = config.max_attempts_per_task
        self._max_wall_seconds_per_task = config.max_wall_seconds_per_task
        self._total_spent_usd = initial_spent_usd
        self._reserved_usd = 0.0

    @property
    def total_spent_usd(self) -> float:
        return self._total_spent_usd

    def authorize(self, state: State, planned: PlannedCall) -> bool:
        if len(state.attempts) >= self._max_attempts_per_task:
            return False
        if state.escalations > self._max_escalations:
            return False
        if state.elapsed_s >= self._max_wall_seconds_per_task:
            return False
        if state.spent_usd + planned.max_cost_usd > self._max_usd_per_task:
            return False
        if self._total_spent_usd + self._reserved_usd + planned.max_cost_usd > self._max_total_usd:
            return False
        return True

    @contextmanager
    def hold(self, amount_usd: float) -> Iterator[None]:
        """Reserve planned max_cost_usd across concurrent in-flight tasks."""
        self._reserved_usd += amount_usd
        try:
            yield
        finally:
            self._reserved_usd = max(0.0, self._reserved_usd - amount_usd)

    def record(self, cost_usd: float) -> None:
        self._total_spent_usd += cost_usd
