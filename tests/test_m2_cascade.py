import asyncio
import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from typer.testing import CliRunner

from aec.budget import StrictBudgetController
from aec.cache import ResponseCache
from aec.cli import app
from aec.config import BudgetConfig
from aec.executor.mock import MockExecutor, ScriptedResponse
from aec.harness import check_frozen_test_guard, run_strategy_split, solve_task
from aec.models import LevelConfig, Task, Usage
from aec.policy.cascade import CascadePolicy, FixedPolicy
from aec.report import generate_summary_table
from aec.router.fixed import FixedRouter
from aec.trace import TraceLogger
from aec.verifier.sql_oracle import SqlOracleVerifier


def _levels() -> dict[str, LevelConfig]:
    prices = {
        "L0": (0.25, 1.25),
        "L1": (0.25, 1.25),
        "L2": (3.0, 15.0),
        "L3": (15.0, 75.0),
    }
    out: dict[str, LevelConfig] = {}
    for lid, (pin, pout) in prices.items():
        out[lid] = LevelConfig(
            id=lid,
            provider="mock",
            model=f"model-{lid}",
            request_params={"effort": lid},
            max_output_tokens=100,
            temperature=0.0,
            price_in_per_mtok=pin,
            price_out_per_mtok=pout,
            price_cache_read_per_mtok=0.0,
            price_cache_write_per_mtok=0.0,
            price_as_of=date(2026, 1, 1),
        )
    return out


def _setup_db(tmp_path: Path) -> SqlOracleVerifier:
    db_path = tmp_path / "db" / "shop" / "shop.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE items (id INT, name TEXT);")
    conn.executemany("INSERT INTO items VALUES (?, ?);", [(1, "pen"), (2, "cup")])
    conn.commit()
    conn.close()
    return SqlOracleVerifier(tmp_path / "db")


def _task(tid: str = "t1", db_id: str = "shop") -> Task:
    return Task(
        id=tid,
        dataset="spider",
        difficulty="medium",
        question="List item names",
        db_id=db_id,
        schema_text="CREATE TABLE items (id INT, name TEXT);",
        gold_sql="SELECT name FROM items",
    )


def _budget(
    *,
    max_total: float = 10.0,
    max_task: float = 5.0,
    max_esc: int = 3,
    max_att: int = 6,
) -> StrictBudgetController:
    return StrictBudgetController(
        BudgetConfig(
            max_total_usd=max_total,
            max_usd_per_task=max_task,
            max_escalations=max_esc,
            max_attempts_per_task=max_att,
            max_wall_seconds_per_task=30.0,
        )
    )


def test_cascade_pass_l0_and_pass_l2_after_two_failures(tmp_path: Path) -> None:
    oracle = _setup_db(tmp_path)
    levels = _levels()
    logger = TraceLogger(tmp_path / "run")

    # 1) Pass at L0
    t1 = _task("t_l0")
    mock1 = MockExecutor(
        responses={
            ("t_l0", "L0"): [
                ScriptedResponse(
                    output="SELECT name FROM items", usage=Usage(tokens_in=50, tokens_out=10)
                )
            ]
        }
    )
    res1 = asyncio.run(
        solve_task(
            task=t1,
            strategy_name="S4",
            router=FixedRouter("L0"),
            policy=CascadePolicy(["L0", "L1", "L2", "L3"], max_escalations=3),
            executors_by_provider={"mock": mock1},
            levels_by_id=levels,
            driving_verifier=oracle,
            oracle_verifier=oracle,
            budget=_budget(),
            logger=logger,
            cache=None,
            run_id="r1",
            seed=1,
            config_hash="h",
            git_commit="g",
        )
    )
    assert res1.final_status == "passed"
    assert res1.final_level_id == "L0"
    assert res1.n_attempts == 1
    assert res1.escalations == 0
    assert res1.oracle_correct is True

    # 2) Pass at L2 after L0 and L1 fail
    t2 = _task("t_l2")
    mock2 = MockExecutor(
        responses={
            ("t_l2", "L0"): [
                ScriptedResponse(
                    output="SELECT id FROM items", usage=Usage(tokens_in=50, tokens_out=10)
                )
            ],
            ("t_l2", "L1"): [
                ScriptedResponse(
                    output="SELECT bad FROM items", usage=Usage(tokens_in=50, tokens_out=10)
                )
            ],
            ("t_l2", "L2"): [
                ScriptedResponse(
                    output="```sql\nSELECT name FROM items;\n```",
                    usage=Usage(tokens_in=50, tokens_out=10),
                )
            ],
        }
    )
    res2 = asyncio.run(
        solve_task(
            task=t2,
            strategy_name="S4",
            router=FixedRouter("L0"),
            policy=CascadePolicy(["L0", "L1", "L2", "L3"], max_escalations=3),
            executors_by_provider={"mock": mock2},
            levels_by_id=levels,
            driving_verifier=oracle,
            oracle_verifier=oracle,
            budget=_budget(),
            logger=logger,
            cache=None,
            run_id="r1",
            seed=1,
            config_hash="h",
            git_commit="g",
        )
    )
    logger.close()
    assert res2.final_status == "passed"
    assert res2.final_level_id == "L2"
    assert res2.n_attempts == 3
    assert res2.escalations == 2
    assert res2.oracle_correct is True


def test_cascade_budget_denial_max_escalations_top_fail_and_blocked(tmp_path: Path) -> None:
    oracle = _setup_db(tmp_path)
    levels = _levels()
    logger = TraceLogger(tmp_path / "run_stops")

    # Budget denial mid-cascade: L0 + L1 fit, L2/L3 planned max_cost_usd exceeds 0.002
    t_bud = _task("t_bud")
    mock_fail = MockExecutor(default_output="SELECT id FROM items")
    res_bud = asyncio.run(
        solve_task(
            task=t_bud,
            strategy_name="S4",
            router=FixedRouter("L0"),
            policy=CascadePolicy(["L0", "L1", "L2", "L3"], max_escalations=3),
            executors_by_provider={"mock": mock_fail},
            levels_by_id=levels,
            driving_verifier=oracle,
            oracle_verifier=oracle,
            budget=_budget(max_task=0.001),
            logger=logger,
            cache=None,
            run_id="r2",
            seed=1,
            config_hash="h",
            git_commit="g",
        )
    )
    assert res_bud.final_status == "budget_exceeded"
    assert res_bud.n_attempts == 2
    assert res_bud.final_level_id == "L1"

    # max_escalations = 1 stops at L1
    res_max = asyncio.run(
        solve_task(
            task=_task("t_max"),
            strategy_name="S4",
            router=FixedRouter("L0"),
            policy=CascadePolicy(["L0", "L1", "L2", "L3"], max_escalations=1),
            executors_by_provider={"mock": MockExecutor(default_output="SELECT id FROM items")},
            levels_by_id=levels,
            driving_verifier=oracle,
            oracle_verifier=oracle,
            budget=_budget(max_esc=3),
            logger=logger,
            cache=None,
            run_id="r2",
            seed=1,
            config_hash="h",
            git_commit="g",
        )
    )
    assert res_max.final_status == "failed"
    assert res_max.final_level_id == "L1"
    assert res_max.escalations == 1

    # Top-level fail on P2b [L0, L2, L3]
    res_top = asyncio.run(
        solve_task(
            task=_task("t_top"),
            strategy_name="S7",
            router=FixedRouter("L0"),
            policy=CascadePolicy(["L0", "L2", "L3"], max_escalations=3),
            executors_by_provider={"mock": MockExecutor(default_output="SELECT id FROM items")},
            levels_by_id=levels,
            driving_verifier=oracle,
            oracle_verifier=oracle,
            budget=_budget(),
            logger=logger,
            cache=None,
            run_id="r2",
            seed=1,
            config_hash="h",
            git_commit="g",
        )
    )
    assert res_top.final_status == "failed"
    assert res_top.final_level_id == "L3"
    assert res_top.n_attempts == 3

    # Blocked when DB missing -> zero escalations
    res_blk = asyncio.run(
        solve_task(
            task=_task("t_blk", db_id="missing_db"),
            strategy_name="S4",
            router=FixedRouter("L0"),
            policy=CascadePolicy(["L0", "L1", "L2", "L3"], max_escalations=3),
            executors_by_provider={"mock": MockExecutor(default_output="SELECT name FROM items")},
            levels_by_id=levels,
            driving_verifier=oracle,
            oracle_verifier=oracle,
            budget=_budget(),
            logger=logger,
            cache=None,
            run_id="r2",
            seed=1,
            config_hash="h",
            git_commit="g",
        )
    )
    logger.close()
    assert res_blk.final_status == "blocked"
    assert res_blk.escalations == 0
    assert res_blk.n_attempts == 1


def test_harness_shared_cache_resume_50_tasks_and_report(tmp_path: Path) -> None:
    oracle = _setup_db(tmp_path)
    levels = _levels()
    tasks = [_task(f"dev_{i}") for i in range(50)]

    # 35 tasks pass at L0, 15 fail at L0/L1 and pass at L2
    responses: dict[tuple[str, str], list[ScriptedResponse]] = {}
    for i, t in enumerate(tasks):
        ok = ScriptedResponse(
            output="SELECT name FROM items", usage=Usage(tokens_in=80, tokens_out=20)
        )
        bad = ScriptedResponse(
            output="SELECT id FROM items", usage=Usage(tokens_in=80, tokens_out=20)
        )
        responses[(t.id, "L3")] = [ok]
        if i < 35:
            responses[(t.id, "L0")] = [ok]
        else:
            responses[(t.id, "L0")] = [bad]
            responses[(t.id, "L1")] = [bad]
            responses[(t.id, "L2")] = [ok]

    mock = MockExecutor(responses=responses)
    cache = ResponseCache(tmp_path / "cache.db")
    run_dir = tmp_path / "results" / "dev50"

    # Run S1 (Fixed L0)
    asyncio.run(
        run_strategy_split(
            tasks=tasks,
            strategy_name="S1",
            split="dev",
            router=FixedRouter("L0"),
            policy=FixedPolicy(),
            executors_by_provider={"mock": mock},
            levels_by_id=levels,
            driving_verifier=None,
            oracle_verifier=oracle,
            budget=_budget(max_total=50.0),
            run_dir=run_dir,
            cache=cache,
            run_id="dev50",
            seed=1234,
            concurrency=8,
            config_hash="cfg1",
        )
    )
    calls_after_s1 = len(mock.calls)
    assert calls_after_s1 == 50

    # Resume check: re-running S1 skips all 50 completed tasks (0 new calls)
    resumed = asyncio.run(
        run_strategy_split(
            tasks=tasks,
            strategy_name="S1",
            split="dev",
            router=FixedRouter("L0"),
            policy=FixedPolicy(),
            executors_by_provider={"mock": mock},
            levels_by_id=levels,
            driving_verifier=None,
            oracle_verifier=oracle,
            budget=_budget(max_total=50.0),
            run_dir=run_dir,
            cache=cache,
            run_id="dev50",
            seed=1234,
            concurrency=8,
            config_hash="cfg1",
        )
    )
    assert resumed == []
    assert len(mock.calls) == 50

    # Run S2 (Fixed L3)
    asyncio.run(
        run_strategy_split(
            tasks=tasks,
            strategy_name="S2",
            split="dev",
            router=FixedRouter("L3"),
            policy=FixedPolicy(),
            executors_by_provider={"mock": mock},
            levels_by_id=levels,
            driving_verifier=None,
            oracle_verifier=oracle,
            budget=_budget(max_total=50.0),
            run_dir=run_dir,
            cache=cache,
            run_id="dev50",
            seed=1234,
            concurrency=8,
            config_hash="cfg1",
        )
    )
    assert len(mock.calls) == 100

    # Run S4 (Cascade): reuses all 50 L0 calls from S1 via shared cache -> only 15*2=30 new calls!
    asyncio.run(
        run_strategy_split(
            tasks=tasks,
            strategy_name="S4",
            split="dev",
            router=FixedRouter("L0"),
            policy=CascadePolicy(["L0", "L1", "L2", "L3"], max_escalations=3),
            executors_by_provider={"mock": mock},
            levels_by_id=levels,
            driving_verifier=oracle,
            oracle_verifier=oracle,
            budget=_budget(max_total=50.0),
            run_dir=run_dir,
            cache=cache,
            run_id="dev50",
            seed=1234,
            concurrency=8,
            config_hash="cfg1",
        )
    )
    cache.close()
    assert len(mock.calls) == 130
    assert (run_dir / "manifest.json").exists()

    table = generate_summary_table(run_dir)
    assert "| S1 | 50 | 70.0 [" in table
    assert "| S2 | 50 | 100.0 [" in table
    assert "| S4 | 50 | 100.0 [" in table

    runner = CliRunner()
    cli_res = runner.invoke(
        app, ["report", "--run-id", "dev50", "--results-dir", str(tmp_path / "results")]
    )
    assert cli_res.exit_code == 0
    assert "| S4 | 50 | 100.0 [" in cli_res.output


def test_frozen_test_guard_and_unverified_refusal(tmp_path: Path) -> None:
    splits = tmp_path / "splits.json"
    splits.write_text(json.dumps({"config_hash": "abc", "test": ["t1"]}), encoding="utf-8")

    with pytest.raises(PermissionError, match="without --final"):
        check_frozen_test_guard(split="test", final=False, splits_path=splits, config_hash="abc")

    with pytest.raises(PermissionError, match="mismatch"):
        check_frozen_test_guard(split="test", final=True, splits_path=splits, config_hash="wrong")

    assert check_frozen_test_guard(
        split="test", final=True, splits_path=splits, config_hash="abc"
    ) == ["t1"]

    # CLI refuses unverified levels.yaml containing TODO_VERIFY
    unverified_levels = tmp_path / "unverified_levels.yaml"
    unverified_levels.write_text(
        """
ladder: [L0]
levels:
  - id: L0
    provider: anthropic
    model: claude-haiku-5-5
    request_params: { output_config: { effort: TODO_VERIFY } }
    max_output_tokens: 1024
    temperature: 0.0
    price_in_per_mtok: TODO_VERIFY
    price_out_per_mtok: TODO_VERIFY
    price_cache_read_per_mtok: TODO_VERIFY
    price_cache_write_per_mtok: TODO_VERIFY
    price_as_of: TODO_VERIFY
""",
        encoding="utf-8",
    )
    runner = CliRunner()
    root = Path(__file__).resolve().parent.parent
    res = runner.invoke(
        app,
        [
            "run",
            "--config",
            str(root / "configs" / "experiments.yaml"),
            "--split",
            "dev",
            "--strategy",
            "S1",
            "--levels",
            str(unverified_levels),
            "--policies",
            str(root / "configs" / "policies.yaml"),
        ],
    )
    assert res.exit_code != 0
    assert isinstance(res.exception, ValueError)
    assert "TODO_VERIFY" in str(res.exception)
