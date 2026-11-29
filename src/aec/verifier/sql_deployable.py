import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

from aec.models import Task, VerifierResult
from aec.verifier.sql_oracle import (
    execute_readonly_sqlite,
    resolve_task_db_path,
    validate_single_select,
)


class SqlDeployableVerifier:
    """Production-safe SQL verifier that NEVER accesses task.gold_sql."""

    def __init__(
        self,
        db_dir: Path,
        *,
        db_dirs_by_dataset: dict[str, Path] | None = None,
        timeout_s: float = 10.0,
        row_cap: int = 10000,
        require_non_empty: bool = True,
        agreement_threshold: float = 0.66,
    ) -> None:
        self._db_dir = db_dir
        self._db_dirs_by_dataset = db_dirs_by_dataset
        self._timeout_s = timeout_s
        self._row_cap = row_cap
        self._require_non_empty = require_non_empty
        self._agreement_threshold = agreement_threshold

    def _db_path(self, db_id: str, dataset: str = "") -> Path:
        return resolve_task_db_path(
            self._db_dir, self._db_dirs_by_dataset, dataset=dataset, db_id=db_id
        )

    def _run_one(self, task: Task, output: str) -> tuple[VerifierResult, tuple[Any, ...] | None]:
        if validate_single_select(output) is None:
            return (
                VerifierResult(
                    passed=False,
                    signal="parse_error",
                    detail="Output is not a single SELECT/WITH statement.",
                ),
                None,
            )

        db_path = self._db_path(task.db_id, task.dataset)
        if not db_path.exists():
            return (
                VerifierResult(
                    passed=False,
                    signal="exec_error",
                    detail=f"BLOCKED: missing database file {db_path.name}",
                ),
                None,
            )

        try:
            rows = execute_readonly_sqlite(
                db_path, output, timeout_s=self._timeout_s, row_cap=self._row_cap
            )
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e).lower():
                return (
                    VerifierResult(
                        passed=False, signal="timeout", detail="SQL execution timed out."
                    ),
                    None,
                )
            return VerifierResult(passed=False, signal="exec_error", detail=str(e)), None
        except Exception as e:  # noqa: BLE001
            return VerifierResult(passed=False, signal="exec_error", detail=str(e)), None

        if self._require_non_empty and len(rows) == 0:
            return (
                VerifierResult(passed=False, signal="empty", detail="Query returned 0 rows."),
                None,
            )

        canonical = tuple(sorted(Counter(rows).items(), key=lambda kv: repr(kv[0])))
        return VerifierResult(
            passed=True, signal="ok", detail="Executable non-empty SQL."
        ), canonical

    def check(self, task: Task, output: str) -> VerifierResult:
        vr, _ = self._run_one(task, output)
        return vr

    def check_consistency(self, task: Task, outputs: list[str]) -> tuple[VerifierResult, str]:
        """Score k samples by execution agreement; returns (VerifierResult, majority_output)."""
        if not outputs:
            return VerifierResult(passed=False, signal="empty", detail="No samples provided."), ""

        sigs: list[tuple[Any, ...]] = []
        sig_to_out: dict[tuple[Any, ...], str] = {}
        for out in outputs:
            vr, sig = self._run_one(task, out)
            if vr.passed and sig is not None:
                sigs.append(sig)
                sig_to_out.setdefault(sig, out)

        if not sigs:
            return self.check(task, outputs[0]), outputs[0]

        best_sig, best_count = Counter(sigs).most_common(1)[0]
        agreement = best_count / len(outputs)
        chosen = sig_to_out[best_sig]
        if agreement >= self._agreement_threshold:
            return (
                VerifierResult(
                    passed=True,
                    signal="ok",
                    detail=f"Self-consistency {best_count}/{len(outputs)} ({agreement:.2f}).",
                ),
                chosen,
            )
        return (
            VerifierResult(
                passed=False,
                signal="inconsistent",
                detail=(
                    f"Self-consistency {best_count}/{len(outputs)} < "
                    f"{self._agreement_threshold:.2f}."
                ),
            ),
            chosen,
        )
