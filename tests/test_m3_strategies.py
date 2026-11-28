import asyncio
import json
import sqlite3
from pathlib import Path

import pytest
from typer.testing import CliRunner

from aec.budget import StrictBudgetController
from aec.cli import app
from aec.config import BudgetConfig
from aec.executor.mock import MockExecutor, ScriptedResponse
from aec.harness import extract_sql_and_confidence, solve_task
from aec.models import LevelConfig, Task, Usage
from aec.policy.scaffolding import CascadeScaffoldPolicy
from aec.policy.selfescalate import SelfEscalatePolicy
from aec.router.fixed import FixedRouter
from aec.router.static import StaticRouter, estimate_difficulty, tune_static_thresholds
from aec.trace import TraceLogger
from aec.verifier.sql_deployable import SqlDeployableVerifier
from aec.verifier.sql_oracle import SqlOracleVerifier


def _setup_db(tmp_path: Path) -> Path:
    db_dir = tmp_path / "db"
    db_path = db_dir / "shop" / "shop.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE items (id INT, name TEXT);")
    conn.executemany("INSERT INTO items VALUES (?, ?);", [(1, "pen"), (2, "cup")])
    conn.commit()
    conn.close()
    return db_dir


def _levels() -> dict[str, LevelConfig]:
    from datetime import date

    return {
        lid: LevelConfig(
            id=lid,
            provider="mock",
            model=f"m-{lid}",
            request_params={"effort": lid},
            max_output_tokens=100,
            temperature=0.0,
            price_in_per_mtok=1.0,
            price_out_per_mtok=2.0,
            price_cache_read_per_mtok=0.0,
            price_cache_write_per_mtok=0.0,
            price_as_of=date(2026, 1, 1),
        )
        for lid in ("L0", "L1", "L2", "L3")
    }


def _budget() -> StrictBudgetController:
    return StrictBudgetController(
        BudgetConfig(
            max_total_usd=50.0,
            max_usd_per_task=5.0,
            max_escalations=3,
            max_attempts_per_task=12,
            max_wall_seconds_per_task=30.0,
        )
    )


def test_static_router_and_tuning() -> None:
    router = StaticRouter()
    easy = Task(
        id="e",
        dataset="spider",
        difficulty="easy",
        question="List items",
        db_id="shop",
        schema_text="CREATE TABLE items(id INT);",
    )
    extra = Task(
        id="x",
        dataset="bird",
        difficulty="extra",
        question="Find nested window having except " + "x" * 200,
        db_id="shop",
        schema_text="\n".join(f"CREATE TABLE t{i}(id INT);" for i in range(5)),
    )
    assert estimate_difficulty(easy) == "easy"
    assert router.route(easy) == "L0"
    assert estimate_difficulty(extra) == "extra"
    assert router.route(extra) == "L3"

    tuned = tune_static_thresholds([easy, extra], {"e": True, "x": False})
    assert "many_tables" in tuned and "long_question_chars" in tuned


def test_deployable_verifier_sentinel_never_reads_gold_sql(tmp_path: Path) -> None:
    db_dir = _setup_db(tmp_path)
    deployable = SqlDeployableVerifier(db_dir, require_non_empty=True, agreement_threshold=0.66)

    class _GoldSentinelTask(Task):
        @property
        def gold_sql(self) -> str | None:  # type: ignore[override]
            raise AssertionError("Deployable verifier accessed gold_sql!")

    sentinel_task = _GoldSentinelTask(
        id="s1",
        dataset="custom",
        difficulty="easy",
        question="List items",
        db_id="shop",
        schema_text="CREATE TABLE items (id INT, name TEXT);",
    )

    assert deployable.check(sentinel_task, "SELECT name FROM items").passed is True
    assert (
        deployable.check(sentinel_task, "SELECT name FROM items WHERE id = 999").signal == "empty"
    )
    vr_ok, chosen = deployable.check_consistency(
        sentinel_task,
        ["SELECT name FROM items", "SELECT name FROM items", "SELECT id FROM items"],
    )
    assert vr_ok.passed is True
    assert chosen == "SELECT name FROM items"

    vr_bad, _ = deployable.check_consistency(
        sentinel_task,
        ["SELECT name FROM items", "SELECT id FROM items", "SELECT 1"],
    )
    assert vr_bad.passed is False
    assert vr_bad.signal == "inconsistent"


def test_self_escalate_s5b_and_scaffolding_p4_and_confidence(tmp_path: Path) -> None:
    db_dir = _setup_db(tmp_path)
    oracle = SqlOracleVerifier(db_dir)
    levels = _levels()
    logger = TraceLogger(tmp_path / "run_m3")
    task = Task(
        id="t1",
        dataset="spider",
        difficulty="hard",
        question="List item names",
        db_id="shop",
        schema_text="CREATE TABLE items (id INT, name TEXT);",
        gold_sql="SELECT name FROM items",
    )

    # S5b: no verifier; L0 requests escalation, L1 does not -> stops at L1
    mock_s5b = MockExecutor(
        responses={
            ("t1", "L0"): [
                ScriptedResponse(
                    output='{"sql": "SELECT id FROM items", "confidence": 0.2}',
                    usage=Usage(tokens_in=40, tokens_out=10),
                    escalate_tool_called=True,
                    escalate_reason="uncertain",
                )
            ],
            ("t1", "L1"): [
                ScriptedResponse(
                    output="SELECT name FROM items\nCONFIDENCE: 0.91",
                    usage=Usage(tokens_in=40, tokens_out=10),
                    escalate_tool_called=False,
                )
            ],
        }
    )
    res_s5b = asyncio.run(
        solve_task(
            task=task,
            strategy_name="S5b",
            router=FixedRouter("L0"),
            policy=SelfEscalatePolicy(
                ["L0", "L1", "L2", "L3"], max_escalations=3, verifier_required=False
            ),
            executors_by_provider={"mock": mock_s5b},
            levels_by_id=levels,
            driving_verifier=None,
            oracle_verifier=oracle,
            budget=_budget(),
            logger=logger,
            cache=None,
            run_id="r3",
            seed=1,
            config_hash="h",
            git_commit="g",
        )
    )
    assert res_s5b.final_level_id == "L1"
    assert res_s5b.escalations == 1
    assert res_s5b.oracle_correct is True

    # P4 scaffolding: L0 initial fail -> retry fail -> best_of_n=3 (3rd sample passes!)
    bad = ScriptedResponse(output="SELECT id FROM items", usage=Usage(tokens_in=40, tokens_out=10))
    good = ScriptedResponse(
        output="SELECT name FROM items", usage=Usage(tokens_in=40, tokens_out=10)
    )
    mock_p4 = MockExecutor(responses={("t1", "L0"): [bad, bad, bad, bad, good]})
    res_p4 = asyncio.run(
        solve_task(
            task=task,
            strategy_name="S6",
            router=FixedRouter("L0"),
            policy=CascadeScaffoldPolicy(
                ["L0", "L1", "L2", "L3"],
                max_escalations=3,
                retries_with_feedback=1,
                best_of_n=3,
            ),
            executors_by_provider={"mock": mock_p4},
            levels_by_id=levels,
            driving_verifier=oracle,
            oracle_verifier=oracle,
            budget=_budget(),
            logger=logger,
            cache=None,
            run_id="r3",
            seed=1,
            config_hash="h",
            git_commit="g",
        )
    )
    logger.close()
    assert res_p4.final_status == "passed"
    assert res_p4.final_level_id == "L0"
    assert res_p4.n_attempts == 5
    assert res_p4.escalations == 0

    sql, conf = extract_sql_and_confidence('{"sql": "SELECT 1", "confidence": 0.85}')
    assert sql == "SELECT 1" and conf == pytest.approx(0.85)


def test_m3_acceptance_all_strategies_s1_to_s8_50_dev_tasks(tmp_path: Path) -> None:
    db_dir = _setup_db(tmp_path)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    tasks = [
        Task(
            id=f"dev_{i}",
            dataset="spider",
            difficulty="easy",
            question="List item names",
            db_id="shop",
            schema_text="CREATE TABLE items (id INT, name TEXT);",
            gold_sql="SELECT name FROM items",
        )
        for i in range(50)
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
    price_in_per_mtok: 1.0
    price_out_per_mtok: 2.0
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
    exp_yaml.write_text(
        f"""
experiment:
  name: m3-all
  seed: 1234
  datasets: [spider_dev]
  splits_file: {json.dumps(str(tmp_path / "splits.json"))}
  concurrency: 8
  budget:
    max_total_usd: 50.0
    max_usd_per_task: 5.0
    max_escalations: 3
    max_attempts_per_task: 10
    max_wall_seconds_per_task: 60
  strategies:
    S1: {{ router: fixed, level: L0, policy: P0, verifier: none }}
    S2: {{ router: fixed, level: L3, policy: P0, verifier: none }}
    S3: {{ router: static, policy: P1, verifier: none }}
    S4: {{ router: fixed, level: L0, policy: P2, verifier: oracle }}
    S5: {{ router: fixed, level: L0, policy: P3, verifier: oracle }}
    S5b: {{ router: fixed, level: L0, policy: P3b, verifier: none }}
    S6: {{ router: fixed, level: L0, policy: P4, verifier: oracle }}
    S7: {{ router: fixed, level: L0, policy: P2b, verifier: oracle }}
    S8: {{ router: fixed, level: L0, policy: P2, verifier: deployable }}
  stats: {{ bootstrap_resamples: 100, noninferiority_margin_pp: 2.0, cost_reduction_target: 0.40 }}
""",
        encoding="utf-8",
    )

    root = Path(__file__).resolve().parent.parent
    results_dir = tmp_path / "results"
    runner = CliRunner()
    res = runner.invoke(
        app,
        [
            "run",
            "--config",
            str(exp_yaml),
            "--split",
            "dev",
            "--strategy",
            "all",
            "--run-id",
            "m3_50",
            "--levels",
            str(levels_yaml),
            "--policies",
            str(root / "configs" / "policies.yaml"),
            "--data-dir",
            str(data_dir),
            "--db-dir",
            str(db_dir),
            "--results-dir",
            str(results_dir),
        ],
    )
    assert res.exit_code == 0, res.output

    rep = runner.invoke(app, ["report", "--run-id", "m3_50", "--results-dir", str(results_dir)])
    assert rep.exit_code == 0
    for sid in ("S1", "S2", "S3", "S4", "S5", "S5b", "S6", "S7", "S8"):
        assert f"| {sid} | 50 |" in rep.output
