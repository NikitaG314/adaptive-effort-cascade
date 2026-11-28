import re
from collections.abc import Iterable
from typing import Any

from aec.models import Task

_DEFAULT_HARD_KEYWORDS = ("nested", "having", "intersect", "except", "window")


def estimate_difficulty(
    task: Task,
    *,
    many_tables: int = 4,
    long_question_chars: int = 200,
    hard_keywords: Iterable[str] = _DEFAULT_HARD_KEYWORDS,
) -> str:
    """Rule-based difficulty classifier returning easy|medium|hard|extra."""
    n_tables = len(re.findall(r"\bCREATE\s+TABLE\b", task.schema_text, flags=re.IGNORECASE))
    q_lower = task.question.lower()
    kw_hits = sum(1 for kw in hard_keywords if kw.lower() in q_lower)
    is_long = len(task.question) >= long_question_chars

    score = 0
    if n_tables >= many_tables:
        score += 2
    elif n_tables >= 2:
        score += 1
    if is_long:
        score += 1
    if kw_hits >= 2:
        score += 2
    elif kw_hits == 1:
        score += 1

    if score <= 0:
        return "easy"
    if score == 1:
        return "medium"
    if score == 2:
        return "hard"
    return "extra"


class StaticRouter:
    """P1: rule-based router mapping estimated difficulty to a start level."""

    def __init__(
        self,
        *,
        rules: dict[str, Any] | None = None,
        level_map: dict[str, str] | None = None,
    ) -> None:
        r = rules or {}
        self._many_tables = int(r.get("many_tables", 4))
        self._long_question_chars = int(r.get("long_question_chars", 200))
        self._hard_keywords = tuple(str(x) for x in r.get("hard_keywords", _DEFAULT_HARD_KEYWORDS))
        self._level_map = level_map or {
            "easy": "L0",
            "medium": "L1",
            "hard": "L2",
            "extra": "L3",
        }

    def route(self, task: Task) -> str:
        label = estimate_difficulty(
            task,
            many_tables=self._many_tables,
            long_question_chars=self._long_question_chars,
            hard_keywords=self._hard_keywords,
        )
        return self._level_map[label]


def tune_static_thresholds(
    tasks: list[Task],
    l0_correct: dict[str, bool],
    *,
    table_candidates: tuple[int, ...] = (2, 3, 4, 5),
    char_candidates: tuple[int, ...] = (120, 160, 200, 260),
) -> dict[str, int]:
    """Dev-only grid search selecting thresholds that maximize L0-vs-hard separation."""
    best_score = -1.0
    best_params = {"many_tables": 4, "long_question_chars": 200}
    for mt in table_candidates:
        for lc in char_candidates:
            easy_ok = [
                l0_correct[t.id]
                for t in tasks
                if t.id in l0_correct
                and estimate_difficulty(t, many_tables=mt, long_question_chars=lc) == "easy"
            ]
            hard_fail = [
                not l0_correct[t.id]
                for t in tasks
                if t.id in l0_correct
                and estimate_difficulty(t, many_tables=mt, long_question_chars=lc) != "easy"
            ]
            if not easy_ok or not hard_fail:
                continue
            sep = (sum(easy_ok) / len(easy_ok)) + (sum(hard_fail) / len(hard_fail))
            if sep > best_score:
                best_score = sep
                best_params = {"many_tables": mt, "long_question_chars": lc}
    return best_params
