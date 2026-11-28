from typing import Protocol

from aec.models import Task, VerifierResult


class Verifier(Protocol):
    def check(self, task: Task, output: str) -> VerifierResult: ...
