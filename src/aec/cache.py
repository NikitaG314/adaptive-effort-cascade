import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from aec.models import Attempt


def hash_json(obj: Any) -> str:
    """Return deterministic SHA-256 hex digest of a JSON-serializable object."""
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def make_cache_key(
    *,
    task_id: str,
    level_id: str,
    prompt_hash: str,
    attempt_index: int,
    seed: int,
    request_params: dict[str, Any],
) -> str:
    """Deterministic cache key per ARCHITECTURE.md section 10."""
    params_hash = hash_json(request_params)
    payload = f"{task_id}|{level_id}|{prompt_hash}|{attempt_index}|{seed}|{params_hash}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ResponseCache:
    """SQLite-backed deterministic response cache storing serialized Attempt objects."""

    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, attempt_json TEXT NOT NULL)"
        )
        self._conn.commit()

    def get(self, key: str) -> Attempt | None:
        row = self._conn.execute("SELECT attempt_json FROM cache WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        return Attempt.model_validate_json(row[0])

    def put(self, key: str, attempt: Attempt) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO cache (key, attempt_json) VALUES (?, ?)",
            (key, attempt.model_dump_json()),
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
