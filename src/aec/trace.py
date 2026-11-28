import sqlite3
from pathlib import Path

from pydantic import BaseModel, ConfigDict


class TraceRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    task_id: str
    strategy: str
    seed: int
    step: int
    level_id: str
    model: str
    request_params_hash: str
    tokens_in: int
    tokens_out: int
    tokens_thinking: int
    cache_read: int
    cache_write: int
    cost_usd: float
    latency_ms: int
    verifier_passed: bool
    verifier_signal: str
    verifier_detail: str
    action: str
    escalation_reason: str | None = None
    verbalized_confidence: float | None = None
    final_status: str | None = None
    oracle_correct: bool | None = None
    cache_hit: bool
    config_hash: str
    git_commit: str
    price_as_of: str


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS attempts (
    run_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    strategy TEXT NOT NULL,
    seed INTEGER NOT NULL,
    step INTEGER NOT NULL,
    level_id TEXT NOT NULL,
    model TEXT NOT NULL,
    request_params_hash TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    tokens_thinking INTEGER NOT NULL,
    cache_read INTEGER NOT NULL,
    cache_write INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    latency_ms INTEGER NOT NULL,
    verifier_passed INTEGER NOT NULL,
    verifier_signal TEXT NOT NULL,
    verifier_detail TEXT NOT NULL,
    action TEXT NOT NULL,
    escalation_reason TEXT,
    verbalized_confidence REAL,
    final_status TEXT,
    oracle_correct INTEGER,
    cache_hit INTEGER NOT NULL,
    config_hash TEXT NOT NULL,
    git_commit TEXT NOT NULL,
    price_as_of TEXT NOT NULL,
    PRIMARY KEY (run_id, task_id, strategy, step)
);
"""


class TraceLogger:
    """Appends per-attempt records to traces.jsonl and mirrors them into SQLite."""

    def __init__(self, run_dir: Path) -> None:
        run_dir.mkdir(parents=True, exist_ok=True)
        self._jsonl_path = run_dir / "traces.jsonl"
        self._conn = sqlite3.connect(run_dir / "traces.db")
        self._conn.execute(_SCHEMA_SQL)
        self._conn.commit()

    def log(self, record: TraceRecord) -> None:
        with self._jsonl_path.open("a", encoding="utf-8") as f:
            f.write(record.model_dump_json() + "\n")

        self._conn.execute(
            """
            INSERT OR REPLACE INTO attempts VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                record.run_id,
                record.task_id,
                record.strategy,
                record.seed,
                record.step,
                record.level_id,
                record.model,
                record.request_params_hash,
                record.tokens_in,
                record.tokens_out,
                record.tokens_thinking,
                record.cache_read,
                record.cache_write,
                record.cost_usd,
                record.latency_ms,
                int(record.verifier_passed),
                record.verifier_signal,
                record.verifier_detail,
                record.action,
                record.escalation_reason,
                record.verbalized_confidence,
                record.final_status,
                None if record.oracle_correct is None else int(record.oracle_correct),
                int(record.cache_hit),
                record.config_hash,
                record.git_commit,
                record.price_as_of,
            ),
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
