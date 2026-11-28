import json
import sqlite3
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from aec.cli import app
from aec.models import Task
from aec.report import generate_report


def _write_mock_configs(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
    db_dir = tmp_path / "db"
    db_path = db_dir / "shop" / "shop.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE items (id INT, name TEXT);")
    conn.executemany("INSERT INTO items VALUES (?, ?);", [(1, "pen"), (2, "cup")])
    conn.commit()
    conn.close()

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    tasks = [
        Task(
            id=f"t_{i}",
            dataset="spider_dev",
            difficulty="easy" if i < 6 else "hard",
            question="List item names",
            db_id="shop",
            schema_text="CREATE TABLE items (id INT, name TEXT);",
            gold_sql="SELECT name FROM items",
        )
        for i in range(10)
    ]
    (data_dir / "spider_dev.jsonl").write_text(
        "\n".join(t.model_dump_json() for t in tasks) + "\n", encoding="utf-8"
    )

    levels_yaml = tmp_path / "levels.yaml"
    levels_yaml.write_text(
        """
ladder: [L0, L1, L2, L3]
levels:
  - id: L0
    provider: mock
    model: mock-l0
    request_params: { effort: low }
    max_output_tokens: 100
    temperature: 0.0
    price_in_per_mtok: 1.0
    price_out_per_mtok: 2.0
    price_cache_read_per_mtok: 0.0
    price_cache_write_per_mtok: 0.0
    price_as_of: 2026-01-01
  - id: L1
    provider: mock
    model: mock-l1
    request_params: { effort: med }
    max_output_tokens: 100
    temperature: null
    price_in_per_mtok: 2.0
    price_out_per_mtok: 4.0
    price_cache_read_per_mtok: 0.0
    price_cache_write_per_mtok: 0.0
    price_as_of: 2026-01-01
  - id: L2
    provider: mock
    model: mock-l2
    request_params: { effort: high }
    max_output_tokens: 100
    temperature: null
    price_in_per_mtok: 3.0
    price_out_per_mtok: 10.0
    price_cache_read_per_mtok: 0.0
    price_cache_write_per_mtok: 0.0
    price_as_of: 2026-01-01
  - id: L3
    provider: mock
    model: mock-l3
    request_params: { effort: max }
    max_output_tokens: 100
    temperature: null
    price_in_per_mtok: 10.0
    price_out_per_mtok: 30.0
    price_cache_read_per_mtok: 0.0
    price_cache_write_per_mtok: 0.0
    price_as_of: 2026-01-01
""",
        encoding="utf-8",
    )

    exp_yaml = tmp_path / "experiments.yaml"
    splits_path = tmp_path / "splits.json"
    exp_yaml.write_text(
        f"""
experiment:
  name: m4-test
  seed: 1234
  datasets: [spider_dev]
  splits_file: {json.dumps(str(splits_path))}
  concurrency: 4
  budget:
    max_total_usd: 20.0
    max_usd_per_task: 5.0
    max_escalations: 3
    max_attempts_per_task: 8
    max_wall_seconds_per_task: 30
  strategies:
    S1: {{ router: fixed, level: L0, policy: P0, verifier: none }}
    S2: {{ router: fixed, level: L3, policy: P0, verifier: none }}
    S4: {{ router: fixed, level: L0, policy: P2, verifier: oracle }}
  stats: {{ bootstrap_resamples: 100, noninferiority_margin_pp: 2.0, cost_reduction_target: 0.40 }}
""",
        encoding="utf-8",
    )
    return exp_yaml, levels_yaml, data_dir, db_dir, splits_path


def test_m4_estimate_freeze_final_guard_and_zero_call_report(
    tmp_path: Path, monkeypatch: Any
) -> None:
    exp_yaml, levels_yaml, data_dir, db_dir, splits_path = _write_mock_configs(tmp_path)
    root = Path(__file__).resolve().parent.parent
    policies_yaml = str(root / "configs" / "policies.yaml")
    results_dir = tmp_path / "results"
    runner = CliRunner()

    # 1. `aec estimate` runs with zero API calls
    est = runner.invoke(
        app,
        [
            "estimate",
            "--config",
            str(exp_yaml),
            "--levels",
            str(levels_yaml),
            "--policies",
            policies_yaml,
            "--data-dir",
            str(data_dir),
        ],
    )
    assert est.exit_code == 0, est.output
    assert "| S1 | 10 |" in est.output and "| S2 | 10 |" in est.output

    # 2. `aec freeze` writes stratified splits + config_hash
    frz = runner.invoke(
        app,
        [
            "freeze",
            "--config",
            str(exp_yaml),
            "--levels",
            str(levels_yaml),
            "--policies",
            policies_yaml,
            "--data-dir",
            str(data_dir),
            "--dev-ratio",
            "0.4",
        ],
    )
    assert frz.exit_code == 0, frz.output
    splits_data = json.loads(splits_path.read_text(encoding="utf-8"))
    assert len(splits_data["dev"]) + len(splits_data["test"]) == 10

    # 3. `--split test` without `--final` is refused; with `--final` succeeds
    denied = runner.invoke(
        app,
        [
            "run",
            "--config",
            str(exp_yaml),
            "--split",
            "test",
            "--strategy",
            "S1",
            "--levels",
            str(levels_yaml),
            "--policies",
            policies_yaml,
            "--data-dir",
            str(data_dir),
            "--db-dir",
            str(db_dir),
            "--results-dir",
            str(results_dir),
        ],
    )
    assert denied.exit_code != 0
    assert isinstance(denied.exception, PermissionError)

    ok_final = runner.invoke(
        app,
        [
            "run",
            "--config",
            str(exp_yaml),
            "--split",
            "test",
            "--strategy",
            "all",
            "--final",
            "--run-id",
            "m4_final",
            "--levels",
            str(levels_yaml),
            "--policies",
            policies_yaml,
            "--data-dir",
            str(data_dir),
            "--db-dir",
            str(db_dir),
            "--results-dir",
            str(results_dir),
        ],
    )
    assert ok_final.exit_code == 0, ok_final.output

    # 4. Report regenerates from traces with ZERO executor/API calls
    def _forbid_executor(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("aec report must not construct or call any executor!")

    monkeypatch.setattr("aec.cli.create_executor", _forbid_executor)
    rep = runner.invoke(
        app,
        [
            "report",
            "--run-id",
            "m4_final",
            "--results-dir",
            str(results_dir),
            "--data-dir",
            str(data_dir),
            "--bootstrap-resamples",
            "200",
        ],
    )
    assert rep.exit_code == 0, rep.output
    assert "Strategy Metrics (95% Bootstrap CI)" in rep.output
    assert "Escalation Funnel" in rep.output
    assert "Per-Difficulty Breakdown" in rep.output
    assert (results_dir / "m4_final" / "pareto.png").exists()
    assert (results_dir / "m4_final" / "summary.md").exists()

    # Direct call also works
    direct = generate_report(results_dir / "m4_final", n_resamples=100)
    assert "Wasted Spend ($)" in direct
