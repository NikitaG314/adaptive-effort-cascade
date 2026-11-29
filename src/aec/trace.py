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
    verifier_cost_usd: float = 0.0
    verifier_latency_ms: int = 0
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
    verifier_cost_usd REAL NOT NULL DEFAULT 0.0,
    verifier_latency_ms INTEGER NOT NULL DEFAULT 0,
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
        cols = {str(r[1]) for r in self._conn.execute("PRAGMA table_info(attempts)").fetchall()}
        if "verifier_cost_usd" not in cols:
            self._conn.execute(
                "ALTER TABLE attempts ADD COLUMN verifier_cost_usd REAL NOT NULL DEFAULT 0.0"
            )
        if "verifier_latency_ms" not in cols:
            self._conn.execute(
                "ALTER TABLE attempts ADD COLUMN verifier_latency_ms INTEGER NOT NULL DEFAULT 0"
            )
        self._conn.commit()

    def log(self, record: TraceRecord) -> None:
        with self._jsonl_path.open("a", encoding="utf-8") as f:
            f.write(record.model_dump_json() + "\n")

        self._conn.execute(
            """
            INSERT OR REPLACE INTO attempts (
                run_id, task_id, strategy, seed, step, level_id, model, request_params_hash,
                tokens_in, tokens_out, tokens_thinking, cache_read, cache_write, cost_usd,
                latency_ms, verifier_cost_usd, verifier_latency_ms, verifier_passed,
                verifier_signal, verifier_detail, action, escalation_reason,
                verbalized_confidence, final_status, oracle_correct, cache_hit,
                config_hash, git_commit, price_as_of
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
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
                record.verifier_cost_usd,
                record.verifier_latency_ms,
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

    def completed_tasks(self, run_id: str, strategy: str) -> set[str]:
        rows = self._conn.execute(
            """
            SELECT DISTINCT task_id FROM attempts
            WHERE run_id = ? AND strategy = ? AND final_status IS NOT NULL
            """,
            (run_id, strategy),
        ).fetchall()
        return {str(r[0]) for r in rows}

    def spent_usd(self, run_id: str, strategy: str) -> float:
        row = self._conn.execute(
            """
            SELECT COALESCE(SUM(cost_usd), 0.0) FROM attempts
            WHERE run_id = ? AND strategy = ? AND cache_hit = 0
            """,
            (run_id, strategy),
        ).fetchone()
        return float(row[0]) if row is not None else 0.0

    def mark_task_final(
        self,
        *,
        run_id: str,
        task_id: str,
        strategy: str,
        step: int,
        final_status: str,
        oracle_correct: bool | None,
    ) -> None:
        """Update SQLite final_status and append O(1) updated record to traces.jsonl."""
        self._conn.execute(
            """
            UPDATE attempts
            SET final_status = ?, oracle_correct = ?
            WHERE run_id = ? AND task_id = ? AND strategy = ? AND step = ?
            """,
            (
                final_status,
                None if oracle_correct is None else int(oracle_correct),
                run_id,
                task_id,
                strategy,
                step,
            ),
        )
        self._conn.commit()
        row = self._conn.execute(
            """
            SELECT
                run_id, task_id, strategy, seed, step, level_id, model, request_params_hash,
                tokens_in, tokens_out, tokens_thinking, cache_read, cache_write, cost_usd,
                latency_ms, verifier_cost_usd, verifier_latency_ms, verifier_passed,
                verifier_signal, verifier_detail, action, escalation_reason,
                verbalized_confidence, final_status, oracle_correct, cache_hit,
                config_hash, git_commit, price_as_of
            FROM attempts
            WHERE run_id = ? AND task_id = ? AND strategy = ? AND step = ?
            """,
            (run_id, task_id, strategy, step),
        ).fetchone()
        if row is not None:
            rec = TraceRecord(
                run_id=str(row[0]),
                task_id=str(row[1]),
                strategy=str(row[2]),
                seed=int(row[3]),
                step=int(row[4]),
                level_id=str(row[5]),
                model=str(row[6]),
                request_params_hash=str(row[7]),
                tokens_in=int(row[8]),
                tokens_out=int(row[9]),
                tokens_thinking=int(row[10]),
                cache_read=int(row[11]),
                cache_write=int(row[12]),
                cost_usd=float(row[13]),
                latency_ms=int(row[14]),
                verifier_cost_usd=float(row[15]),
                verifier_latency_ms=int(row[16]),
                verifier_passed=bool(row[17]),
                verifier_signal=str(row[18]),
                verifier_detail=str(row[19]),
                action=str(row[20]),
                escalation_reason=None if row[21] is None else str(row[21]),
                verbalized_confidence=None if row[22] is None else float(row[22]),
                final_status=None if row[23] is None else str(row[23]),
                oracle_correct=None if row[24] is None else bool(row[24]),
                cache_hit=bool(row[25]),
                config_hash=str(row[26]),
                git_commit=str(row[27]),
                price_as_of=str(row[28]),
            )
            with self._jsonl_path.open("a", encoding="utf-8") as f:
                f.write(rec.model_dump_json() + "\n")

    def close(self) -> None:
        self._conn.close()
