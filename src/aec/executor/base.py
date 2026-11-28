from typing import Protocol

from aec.models import Attempt, Context, LevelConfig, PlannedCall, Task


class Executor(Protocol):
    async def run(
        self,
        task: Task,
        level: LevelConfig,
        context: Context,
        *,
        step: int = 0,
    ) -> Attempt: ...

    def estimate(self, task: Task, level: LevelConfig, context: Context) -> PlannedCall: ...
