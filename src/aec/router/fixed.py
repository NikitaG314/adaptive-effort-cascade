from aec.models import Task


class FixedRouter:
    """Always routes tasks to a single configured level ID."""

    def __init__(self, level_id: str) -> None:
        self._level_id = level_id

    def route(self, task: Task) -> str:
        return self._level_id
