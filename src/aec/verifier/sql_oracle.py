import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import quote

from aec.models import Task, VerifierResult

_ALLOWED_SQLITE_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),
}


def resolve_safe_db_path(db_dir: Path, db_id: str) -> Path:
    """Resolve <db_dir>/<db_id>/<db_id>.sqlite while blocking path traversal."""
    if not db_id or Path(db_id).name != db_id or db_id in {".", ".."}:
        raise ValueError(f"Invalid db_id: {db_id!r}")
    base = db_dir.resolve()
    candidate = (base / db_id / f"{db_id}.sqlite").resolve()
    if not candidate.is_relative_to(base):
        raise ValueError(f"Database path escapes db_dir: {db_id!r}")
    return candidate


def _readonly_authorizer(
    action: int, _arg1: str | None, _arg2: str | None, _db: str | None, _trigger: str | None
) -> int:
    return sqlite3.SQLITE_OK if action in _ALLOWED_SQLITE_ACTIONS else sqlite3.SQLITE_DENY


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

    encoded_path = quote(db_path.resolve().as_posix(), safe="/:")
    uri = f"file:{encoded_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.set_authorizer(_readonly_authorizer)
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


def resolve_task_db_path(
    default_db_dir: Path,
    db_dirs_by_dataset: dict[str, Path] | None,
    *,
    dataset: str,
    db_id: str,
) -> Path:
    """Resolve DB path using dataset-specific root when configured, else default_db_dir."""
    if db_dirs_by_dataset:
        ds_key = dataset.lower()
        base_key = ds_key.removesuffix("_dev")
        for key in (ds_key, base_key):
            if key in db_dirs_by_dataset:
                mapped = resolve_safe_db_path(db_dirs_by_dataset[key], db_id)
                if mapped.exists() or not resolve_safe_db_path(default_db_dir, db_id).exists():
                    return mapped
    return resolve_safe_db_path(default_db_dir, db_id)


class SqlOracleVerifier:
    """Compares model SQL execution results against task.gold_sql in a read-only sandbox."""

    def __init__(
        self,
        db_dir: Path,
        *,
        db_dirs_by_dataset: dict[str, Path] | None = None,
        timeout_s: float = 10.0,
        row_cap: int = 10000,
    ) -> None:
        self._db_dir = db_dir
        self._db_dirs_by_dataset = db_dirs_by_dataset
        self._timeout_s = timeout_s
        self._row_cap = row_cap

    def _db_path(self, db_id: str, dataset: str = "") -> Path:
        return resolve_task_db_path(
            self._db_dir, self._db_dirs_by_dataset, dataset=dataset, db_id=db_id
        )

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

        db_path = self._db_path(task.db_id, task.dataset)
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
