from typing import Protocol

from aec.models import Action, State


class EscalationPolicy(Protocol):
    def next(self, state: State) -> Action: ...
