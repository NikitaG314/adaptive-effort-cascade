import asyncio
import json
import sqlite3
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aec.budget import StrictBudgetController
from aec.cache import ResponseCache, hash_json, make_cache_key
from aec.config import BudgetConfig
from aec.cost import compute_cost_usd
from aec.data.loaders import load_tasks_jsonl, prepare_bird, prepare_spider
from aec.executor.anthropic import AnthropicExecutor, parse_anthropic_usage
from aec.executor.factory import create_executor
from aec.executor.gemini import GeminiExecutor, parse_gemini_usage
from aec.executor.mock import MockExecutor, ScriptedResponse
from aec.executor.openai import OpenAIExecutor, parse_openai_usage
from aec.models import Context, LevelConfig, PlannedCall, State, Task, Usage
from aec.trace import TraceLogger, TraceRecord
from aec.verifier.sql_oracle import SqlOracleVerifier


def _level(
    *,
    level_id: str = "L0",
    provider: str = "anthropic",
    price_in: float = 1.0,
    price_out: float = 5.0,
    price_cr: float = 0.1,
    price_cw: float = 1.25,
) -> LevelConfig:
    return LevelConfig(
        id=level_id,
        provider=provider,
        model="test-model",
        request_params={"effort": "low"},
        max_output_tokens=256,
        temperature=0.0,
        price_in_per_mtok=price_in,
        price_out_per_mtok=price_out,
        price_cache_read_per_mtok=price_cr,
        price_cache_write_per_mtok=price_cw,
        price_as_of=date(2026, 1, 1),
    )


def _create_sample_db(db_dir: Path, db_id: str = "shop") -> None:
    db_path = db_dir / db_id / f"{db_id}.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, price INTEGER);")
    conn.executemany(
        "INSERT INTO items (id, name, price) VALUES (?, ?, ?);",
        [(1, "a", 10), (2, "b", 20), (3, "c", 10)],
    )
    conn.commit()
    conn.close()


def test_cost_cache_and_thinking_tokens() -> None:
    lvl = _level(price_in=2.0, price_out=10.0, price_cr=0.2, price_cw=2.5)
    usage = Usage(
        tokens_in=1000,
        tokens_out=500,
        tokens_thinking=200,
        cache_read=4000,
        cache_write=1000,
    )
    # Inclusive output tokens: (1000*2 + 4000*0.2 + 1000*2.5 + 500*10) / 1e6
    expected = (2000 + 800 + 2500 + 5000) / 1_000_000.0
    assert compute_cost_usd(usage, lvl, thinking_billed_separately=False) == pytest.approx(expected)

    # Thinking billed separately: adds 200 * 10 / 1e6
    expected_sep = expected + 2000 / 1_000_000.0
    assert compute_cost_usd(usage, lvl, thinking_billed_separately=True) == pytest.approx(
        expected_sep
    )

    unverified = _level().model_copy(update={"price_in_per_mtok": "TODO_VERIFY"})
    with pytest.raises(ValueError, match="TODO_VERIFY"):
        compute_cost_usd(usage, unverified)


def test_cache_warm_rerun_zero_calls(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path / "cache.db")
    lvl = _level()
    task = Task(
        id="t1",
        dataset="spider",
        difficulty="easy",
        question="Count items",
        db_id="shop",
        schema_text="CREATE TABLE items(id INT);",
    )
    ctx = Context(system_prompt="SQL only", task_prompt="Count items")
    key = make_cache_key(
        task_id=task.id,
        level_id=lvl.id,
        prompt_hash=hash_json({"s": ctx.system_prompt, "t": ctx.task_prompt}),
        attempt_index=0,
        seed=42,
        request_params=lvl.request_params,
    )
    mock = MockExecutor()

    async def run_once() -> None:
        cached = cache.get(key)
        if cached is None:
            attempt = await mock.run(task, lvl, ctx, step=0)
            cache.put(key, attempt)

    asyncio.run(run_once())
    assert len(mock.calls) == 1
    asyncio.run(run_once())
    assert len(mock.calls) == 1
    cache.close()


def test_budget_limits() -> None:
    with pytest.raises(ValueError, match="must be numeric"):
        StrictBudgetController(
            BudgetConfig(
                max_total_usd="TODO_SET",
                max_usd_per_task=1.0,
                max_escalations=2,
                max_attempts_per_task=3,
                max_wall_seconds_per_task=30.0,
            )
        )

    ctrl = StrictBudgetController(
        BudgetConfig(
            max_total_usd=1.0,
            max_usd_per_task=0.5,
            max_escalations=1,
            max_attempts_per_task=2,
            max_wall_seconds_per_task=10.0,
        )
    )
    task = Task(
        id="t1",
        dataset="custom",
        difficulty="easy",
        question="q",
        db_id="shop",
        schema_text="",
    )
    base_state = State(
        task=task,
        level_id="L0",
        attempts=[],
        verifier_results=[],
        spent_usd=0.0,
        elapsed_s=0.0,
        escalations=0,
    )
    plan = PlannedCall(
        level_id="L0", estimated_input_tokens=10, max_output_tokens=10, max_cost_usd=0.2
    )
    assert ctrl.authorize(base_state, plan) is True
    assert (
        ctrl.authorize(
            base_state.model_copy(update={"elapsed_s": 10.0}),
            plan,
        )
        is False
    )
    assert (
        ctrl.authorize(
            base_state.model_copy(update={"escalations": 2}),
            plan,
        )
        is False
    )
    assert (
        ctrl.authorize(
            base_state.model_copy(update={"spent_usd": 0.4}),
            plan,
        )
        is False
    )
    ctrl.record(0.9)
    assert ctrl.authorize(base_state, plan) is False


def test_sql_oracle_sandbox(tmp_path: Path) -> None:
    _create_sample_db(tmp_path, "shop")
    verifier = SqlOracleVerifier(tmp_path, timeout_s=0.05, row_cap=100)
    task = Task(
        id="t1",
        dataset="custom",
        difficulty="easy",
        question="All item names",
        db_id="shop",
        schema_text="CREATE TABLE items(id INT, name TEXT, price INT);",
        gold_sql="SELECT name FROM items",
    )

    assert verifier.check(task, "SELECT name FROM items ORDER BY id DESC").passed is True
    assert verifier.check(task, "DELETE FROM items;").signal == "parse_error"
    assert verifier.check(task, "SELECT 1; SELECT 2;").signal == "parse_error"

    ordered_task = task.model_copy(update={"gold_sql": "SELECT name FROM items ORDER BY id ASC"})
    assert (
        verifier.check(ordered_task, "SELECT name FROM items ORDER BY id DESC").signal == "mismatch"
    )

    slow_sql = (
        "WITH RECURSIVE cnt(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM cnt) SELECT count(*) FROM cnt"
    )
    assert verifier.check(task, slow_sql).signal == "timeout"

    # Path traversal in db_id must be rejected
    bad_db_task = task.model_copy(update={"db_id": "../../etc"})
    with pytest.raises(ValueError, match="Invalid db_id"):
        verifier.check(bad_db_task, "SELECT 1")


def test_provider_usage_parsing_retry_and_factory() -> None:
    ant_raw = SimpleNamespace(
        input_tokens=120,
        output_tokens=50,
        cache_read_input_tokens=300,
        cache_creation_input_tokens=40,
        output_tokens_details=SimpleNamespace(reasoning_tokens=15),
    )
    u_ant = parse_anthropic_usage(ant_raw)
    assert u_ant == Usage(
        tokens_in=120, tokens_out=50, tokens_thinking=15, cache_read=300, cache_write=40
    )

    oai_raw = SimpleNamespace(
        prompt_tokens=500,
        completion_tokens=80,
        prompt_tokens_details=SimpleNamespace(cached_tokens=200),
        completion_tokens_details=SimpleNamespace(reasoning_tokens=25),
    )
    u_oai = parse_openai_usage(oai_raw)
    assert u_oai == Usage(
        tokens_in=300, tokens_out=80, tokens_thinking=25, cache_read=200, cache_write=0
    )

    class _FakeRateLimitError(Exception):
        status_code = 429

    calls = 0

    class _FakeMessages:
        async def create(self, **kwargs: Any) -> Any:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise _FakeRateLimitError("rate limited")
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text="SELECT 1;")],
                usage=ant_raw,
            )

    fake_client = SimpleNamespace(messages=_FakeMessages())
    exec_ant = AnthropicExecutor(client=fake_client, max_retries=2)
    task = Task(
        id="t1", dataset="custom", difficulty="easy", question="q", db_id="d", schema_text=""
    )
    ctx = Context(system_prompt="sys", task_prompt="usr")
    attempt = asyncio.run(exec_ant.run(task, _level(), ctx))
    assert calls == 2
    assert attempt.output == "SELECT 1;"
    assert attempt.usage == u_ant

    bad_lvl = _level().model_copy(
        update={"request_params": {"output_config": {"effort": "TODO_VERIFY"}}}
    )
    with pytest.raises(ValueError, match="TODO_VERIFY"):
        asyncio.run(exec_ant.run(task, bad_lvl, ctx))

    assert isinstance(create_executor("mock"), MockExecutor)
    assert isinstance(create_executor("openai_compatible"), OpenAIExecutor)
    assert isinstance(create_executor("google"), GeminiExecutor)
    assert isinstance(create_executor("gemini"), GeminiExecutor)

    # Gemini usage parsing + separate thinking-token billing + 429 retry via .code
    gem_raw = SimpleNamespace(
        prompt_token_count=1000,
        cached_content_token_count=400,
        candidates_token_count=100,
        thoughts_token_count=300,
    )
    u_gem = parse_gemini_usage(gem_raw)
    assert u_gem == Usage(
        tokens_in=600, tokens_out=100, tokens_thinking=300, cache_read=400, cache_write=0
    )

    class _FakeGem429(Exception):
        code = 429

    gem_calls = 0

    class _FakeGemModels:
        async def generate_content(self, **kwargs: Any) -> Any:
            nonlocal gem_calls
            gem_calls += 1
            if gem_calls == 1:
                raise _FakeGem429("quota")
            return SimpleNamespace(text="SELECT 1;", usage_metadata=gem_raw)

    fake_gem = SimpleNamespace(aio=SimpleNamespace(models=_FakeGemModels()))
    exec_gem = GeminiExecutor(client=fake_gem, max_retries=2)
    gem_lvl = _level(provider="google", price_in=1.0, price_out=4.0, price_cr=0.1, price_cw=0.0)
    gem_lvl = gem_lvl.model_copy(
        update={"request_params": {"thinking_config": {"thinking_level": "low"}}}
    )
    gem_att = asyncio.run(exec_gem.run(task, gem_lvl, ctx))
    assert gem_calls == 2
    assert gem_att.output == "SELECT 1;"
    # (600*1.0 + 400*0.1 + (100+300)*4.0) / 1e6 = (600 + 40 + 1600) / 1e6 = 0.00224
    assert gem_att.cost_usd == pytest.approx(0.00224)


def test_data_loaders(tmp_path: Path) -> None:
    raw_spider = tmp_path / "spider"
    raw_spider.mkdir()
    (raw_spider / "tables.json").write_text(
        json.dumps(
            [
                {
                    "db_id": "shop",
                    "table_names_original": ["items"],
                    "column_names_original": [[-1, "*"], [0, "id"], [0, "name"]],
                    "column_types": ["text", "number", "text"],
                }
            ]
        ),
        encoding="utf-8",
    )
    (raw_spider / "dev.json").write_text(
        json.dumps(
            [{"db_id": "shop", "question": "List items", "query": "SELECT name FROM items"}]
        ),
        encoding="utf-8",
    )
    tasks = prepare_spider(raw_spider, tmp_path / "spider_dev.jsonl")
    assert len(tasks) == 1
    assert load_tasks_jsonl(tmp_path / "spider_dev.jsonl")[0].db_id == "shop"

    raw_bird = tmp_path / "bird"
    raw_bird.mkdir()
    (raw_bird / "dev_tables.json").write_text(
        (raw_spider / "tables.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (raw_bird / "dev.json").write_text(
        json.dumps(
            [
                {
                    "question_id": 7,
                    "db_id": "shop",
                    "question": "Count",
                    "evidence": "each row is one item",
                    "SQL": "SELECT COUNT(*) FROM items",
                    "difficulty": "simple",
                }
            ]
        ),
        encoding="utf-8",
    )
    bird_tasks = prepare_bird(raw_bird, tmp_path / "bird_dev.jsonl")
    assert bird_tasks[0].id == "bird_7"
    assert "Evidence:" in bird_tasks[0].question


def test_m1_acceptance_s1_s2_20_dev_tasks(tmp_path: Path) -> None:
    _create_sample_db(tmp_path, "shop")
    verifier = SqlOracleVerifier(tmp_path)
    l0 = _level(level_id="L0", price_in=1.0, price_out=2.0, price_cr=0.0, price_cw=0.0)
    l3 = _level(level_id="L3", price_in=10.0, price_out=30.0, price_cr=0.0, price_cw=0.0)

    tasks = [
        Task(
            id=f"dev_{i}",
            dataset="spider",
            difficulty="easy",
            question=f"Get item {i}",
            db_id="shop",
            schema_text="CREATE TABLE items(id INT, name TEXT, price INT);",
            gold_sql="SELECT name FROM items",
        )
        for i in range(20)
    ]

    responses = {}
    for t in tasks:
        responses[(t.id, "L0")] = [
            ScriptedResponse(
                output="SELECT name FROM items",
                usage=Usage(tokens_in=100, tokens_out=20),
            )
        ]
        responses[(t.id, "L3")] = [
            ScriptedResponse(
                output="SELECT name FROM items",
                usage=Usage(tokens_in=100, tokens_out=20),
            )
        ]

    mock = MockExecutor(responses=responses)
    budget = StrictBudgetController(
        BudgetConfig(
            max_total_usd=5.0,
            max_usd_per_task=0.5,
            max_escalations=3,
            max_attempts_per_task=4,
            max_wall_seconds_per_task=30.0,
        )
    )
    run_dir = tmp_path / "run_m1"
    logger = TraceLogger(run_dir)

    async def run_strategy(strategy: str, level: LevelConfig) -> float:
        total_cost = 0.0
        for t in tasks:
            ctx = Context(system_prompt="SQL only", task_prompt=t.question)
            state = State(
                task=t,
                level_id=level.id,
                attempts=[],
                verifier_results=[],
                spent_usd=0.0,
                elapsed_s=0.0,
                escalations=0,
            )
            assert budget.authorize(state, mock.estimate(t, level, ctx))
            attempt = await mock.run(t, level, ctx, step=0)
            budget.record(attempt.cost_usd)
            v_res = verifier.check(t, attempt.output)
            logger.log(
                TraceRecord(
                    run_id="run_m1",
                    task_id=t.id,
                    strategy=strategy,
                    seed=1234,
                    step=0,
                    level_id=level.id,
                    model=level.model,
                    request_params_hash=hash_json(level.request_params),
                    tokens_in=attempt.usage.tokens_in,
                    tokens_out=attempt.usage.tokens_out,
                    tokens_thinking=attempt.usage.tokens_thinking,
                    cache_read=attempt.usage.cache_read,
                    cache_write=attempt.usage.cache_write,
                    cost_usd=attempt.cost_usd,
                    latency_ms=attempt.latency_ms,
                    verifier_passed=v_res.passed,
                    verifier_signal=v_res.signal,
                    verifier_detail=v_res.detail,
                    action="stop",
                    final_status="passed" if v_res.passed else "failed",
                    oracle_correct=v_res.passed,
                    cache_hit=False,
                    config_hash="test",
                    git_commit="test",
                    price_as_of=str(level.price_as_of),
                )
            )
            total_cost += attempt.cost_usd
        return total_cost

    s1_cost = asyncio.run(run_strategy("S1", l0))
    s2_cost = asyncio.run(run_strategy("S2", l3))
    logger.close()

    # Hand-computed fixture: 20 tasks * (100*1 + 20*2)/1e6 = 20 * 0.00014 = 0.0028
    assert s1_cost == pytest.approx(0.0028)
    # 20 tasks * (100*10 + 20*30)/1e6 = 20 * 0.0016 = 0.032
    assert s2_cost == pytest.approx(0.032)

    conn = sqlite3.connect(run_dir / "traces.db")
    count = conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    conn.close()
    assert count == 40
    assert len((run_dir / "traces.jsonl").read_text(encoding="utf-8").splitlines()) == 40
