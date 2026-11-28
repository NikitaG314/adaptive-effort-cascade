import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any

from aec.models import Task, VerifierResult

_FORBIDDEN_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX)\b",
    re.IGNORECASE,
)


def _strip_comments_and_strings(sql: str) -> str:
    """Strip SQL comments and string literals to safely check statement structure."""
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    sql = re.sub(r"'(?:''|[^'])*'", "''", sql)
    sql = re.sub(r'"(?:""|[^"])*"', '""', sql)
    return sql


def extract_sql(text: str) -> str:
    """Extract SQL from optional markdown code fences."""
    fenced = re.search(r"```(?:sql|sqlite)?\s*(.*?)```", text, flags=re.IGNORECASE | re.DOTALL)
    return fenced.group(1).strip() if fenced else text.strip()


def validate_single_select(sql: str) -> str | None:
    """Return normalized SQL if it is a single SELECT/WITH statement, else None."""
    cleaned = extract_sql(sql)
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if not cleaned:
        return None
    stripped = _strip_comments_and_strings(cleaned)
    if ";" in stripped:
        return None
    if not re.match(r"^(SELECT|WITH)\b", stripped, re.IGNORECASE):
        return None
    if _FORBIDDEN_KEYWORDS.search(stripped):
        return None
    return cleaned


def _has_top_level_order_by(sql: str) -> bool:
    stripped = _strip_comments_and_strings(sql)
    depth = 0
    for i, ch in enumerate(stripped):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and re.match(r"\bORDER\s+BY\b", stripped[i:], re.IGNORECASE):
            return True
    return False


def execute_readonly_sqlite(
    db_path: Path,
    sql: str,
    *,
    timeout_s: float = 10.0,
    row_cap: int = 10000,
) -> list[tuple[Any, ...]]:
    """Execute a validated SELECT/WITH statement in a read-only SQLite sandbox."""
    validated = validate_single_select(sql)
    if validated is None:
        raise ValueError("Only a single SELECT or WITH statement is allowed.")

    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    deadline = time.monotonic() + timeout_s

    def _progress_handler() -> int:
        return 1 if time.monotonic() > deadline else 0

    conn.set_progress_handler(_progress_handler, 1000)
    try:
        cur = conn.execute(validated)
        rows = cur.fetchmany(row_cap + 1)
        if len(rows) > row_cap:
            rows = rows[:row_cap]
        return [tuple(r) for r in rows]
    finally:
        conn.close()


class SqlOracleVerifier:
    """Compares model SQL execution results against task.gold_sql in a read-only sandbox."""

    def __init__(
        self,
        db_dir: Path,
        *,
        timeout_s: float = 10.0,
        row_cap: int = 10000,
    ) -> None:
        self._db_dir = db_dir
        self._timeout_s = timeout_s
        self._row_cap = row_cap

    def _db_path(self, db_id: str) -> Path:
        return self._db_dir / db_id / f"{db_id}.sqlite"

    def check(self, task: Task, output: str) -> VerifierResult:
        if not task.gold_sql:
            return VerifierResult(
                passed=False,
                signal="exec_error",
                detail="Missing gold_sql on task.",
            )

        if validate_single_select(output) is None:
            return VerifierResult(
                passed=False,
                signal="parse_error",
                detail="Output is not a single SELECT/WITH statement.",
            )

        db_path = self._db_path(task.db_id)
        if not db_path.exists():
            return VerifierResult(
                passed=False,
                signal="exec_error",
                detail=f"BLOCKED: missing database file {db_path.name}",
            )
        try:
            gold_rows = execute_readonly_sqlite(
                db_path, task.gold_sql, timeout_s=self._timeout_s, row_cap=self._row_cap
            )
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e).lower():
                return VerifierResult(passed=False, signal="timeout", detail="Gold SQL timed out.")
            return VerifierResult(passed=False, signal="exec_error", detail=f"Gold SQL error: {e}")

        try:
            pred_rows = execute_readonly_sqlite(
                db_path, output, timeout_s=self._timeout_s, row_cap=self._row_cap
            )
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e).lower():
                return VerifierResult(
                    passed=False, signal="timeout", detail="SQL execution timed out."
                )
            return VerifierResult(passed=False, signal="exec_error", detail=str(e))
        except Exception as e:  # noqa: BLE001
            return VerifierResult(passed=False, signal="exec_error", detail=str(e))

        ordered = _has_top_level_order_by(task.gold_sql)
        matched = pred_rows == gold_rows if ordered else Counter(pred_rows) == Counter(gold_rows)
        if matched:
            return VerifierResult(passed=True, signal="ok", detail="Results match gold SQL.")
        return VerifierResult(
            passed=False,
            signal="mismatch",
            detail=f"Result mismatch (expected {len(gold_rows)} rows, got {len(pred_rows)}).",
        )
