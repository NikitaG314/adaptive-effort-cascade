from typing import Protocol

from aec.models import Task


class Router(Protocol):
    def route(self, task: Task) -> str: ...
