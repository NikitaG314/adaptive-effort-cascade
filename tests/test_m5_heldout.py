from collections import Counter
from pathlib import Path

from aec.data.custom_heldout import prepare_custom_heldout
from aec.verifier.sql_deployable import SqlDeployableVerifier
from aec.verifier.sql_oracle import SqlOracleVerifier, execute_readonly_sqlite


def test_custom_heldout_108_tasks_all_verified(tmp_path: Path) -> None:
    db_dir = tmp_path / "db"
    out_jsonl = tmp_path / "custom_heldout.jsonl"
    tasks = prepare_custom_heldout(db_dir, out_jsonl)

    assert len(tasks) >= 100
    assert len(tasks) == 108
    counts = Counter(t.difficulty for t in tasks)
    assert counts == {"easy": 27, "medium": 27, "hard": 27, "extra": 27}

    oracle = SqlOracleVerifier(db_dir, timeout_s=5.0, row_cap=1000)
    deployable = SqlDeployableVerifier(db_dir, timeout_s=5.0, row_cap=1000, require_non_empty=True)
    db_path = db_dir / "logistics_heldout" / "logistics_heldout.sqlite"

    for task in tasks:
        assert task.gold_sql is not None
        rows = execute_readonly_sqlite(db_path, task.gold_sql, timeout_s=5.0, row_cap=1000)
        assert len(rows) > 0, f"{task.id} returned 0 rows: {task.gold_sql}"
        assert oracle.check(task, task.gold_sql).passed is True, f"Oracle failed on {task.id}"
        assert deployable.check(task, task.gold_sql).passed is True, (
            f"Deployable failed on {task.id}"
        )
