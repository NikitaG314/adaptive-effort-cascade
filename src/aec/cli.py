import asyncio
import json
import random
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Annotated, Any

import typer

from aec.budget import StrictBudgetController
from aec.cache import ResponseCache, hash_json
from aec.config import (
    load_experiment_config,
    load_levels_config,
    load_policies_config,
)
from aec.cost import break_even_l0_pass_rate, compute_cost_usd, ensure_prices_verified
from aec.data.custom_heldout import prepare_custom_heldout
from aec.data.loaders import load_tasks_jsonl, prepare_bird, prepare_spider
from aec.executor.factory import create_executor, create_executors_for_levels
from aec.executor.mock import estimate_planned_call
from aec.harness import (
    SYSTEM_PROMPT,
    build_task_prompt,
    check_frozen_test_guard,
    run_strategy_split,
)
from aec.models import Context, Task, Usage
from aec.policy.base import EscalationPolicy
from aec.policy.cascade import CascadePolicy, FixedPolicy
from aec.policy.scaffolding import CascadeScaffoldPolicy
from aec.policy.selfescalate import SelfEscalatePolicy
from aec.report import generate_report
from aec.router.base import Router
from aec.router.fixed import FixedRouter
from aec.router.static import StaticRouter
from aec.trace import TraceLogger
from aec.verifier.base import Verifier
from aec.verifier.sql_deployable import SqlDeployableVerifier
from aec.verifier.sql_oracle import SqlOracleVerifier

app = typer.Typer(
    name="aec",
    help="Adaptive Effort Cascade (aec) evaluation harness and CLI.",
    no_args_is_help=True,
)


def _build_router(
    router_name: str,
    level: str | None,
    default_level: str,
    static_cfg: dict[str, Any] | None = None,
) -> Router:
    if router_name == "fixed":
        return FixedRouter(level or default_level)
    if router_name == "static":
        cfg = static_cfg or {}
        raw_rules = cfg.get("rules")
        raw_map = cfg.get("map")
        rules: dict[str, Any] | None = raw_rules if isinstance(raw_rules, dict) else None
        lmap: dict[str, str] | None = (
            {str(k): str(v) for k, v in raw_map.items()} if isinstance(raw_map, dict) else None
        )
        return StaticRouter(rules=rules, level_map=lmap)
    raise ValueError(f"Unsupported router {router_name!r}.")


def _build_policy(
    policy_id: str,
    policies_map: dict[str, dict[str, object]],
    default_ladder: list[str],
    max_escalations: int,
) -> EscalationPolicy:
    spec = policies_map[policy_id]
    ptype = spec.get("type")
    raw_ladder = spec.get("ladder", default_ladder)
    ladder = [str(x) for x in raw_ladder] if isinstance(raw_ladder, list) else default_ladder
    if ptype in {"fixed", "static_route"}:
        return FixedPolicy()
    if ptype == "cascade":
        return CascadePolicy(ladder, max_escalations=max_escalations)
    if ptype == "self_escalate":
        ver_req = bool(spec.get("verifier_required", True))
        return SelfEscalatePolicy(
            ladder, max_escalations=max_escalations, verifier_required=ver_req
        )
    if ptype == "cascade_scaffold":
        retries = spec.get("retries_with_feedback", 1)
        bon = spec.get("best_of_n", 3)
        return CascadeScaffoldPolicy(
            ladder,
            max_escalations=max_escalations,
            retries_with_feedback=int(retries) if isinstance(retries, int) else 1,
            best_of_n=int(bon) if isinstance(bon, int) else 3,
        )
    raise ValueError(f"Unsupported policy type {ptype!r}.")


@app.command()
def run(
    config: str = typer.Option(..., "--config", help="Path to experiments.yaml"),
    split: str = typer.Option("dev", "--split", help="Dataset split (dev or test)"),
    strategy: str = typer.Option(..., "--strategy", help="Strategy ID (e.g. S1..S8)"),
    final: bool = typer.Option(False, "--final", help="Required when running on frozen test split"),
    run_id: str | None = typer.Option(
        None, "--run-id", help="Optional run ID for results/<run-id>"
    ),
    levels_path: Annotated[Path, typer.Option("--levels", help="Path to levels.yaml")] = Path(
        "configs/levels.yaml"
    ),
    policies_path: Annotated[Path, typer.Option("--policies", help="Path to policies.yaml")] = Path(
        "configs/policies.yaml"
    ),
    data_dir: Annotated[Path, typer.Option("--data-dir", help="Processed JSONL data dir")] = Path(
        "data/processed"
    ),
    db_dir: Annotated[Path, typer.Option("--db-dir", help="Spider/custom SQLite root")] = Path(
        "data/raw/spider/database"
    ),
    bird_db_dir: Annotated[
        Path, typer.Option("--bird-db-dir", help="BIRD SQLite databases root")
    ] = Path("data/raw/bird/dev_databases"),
    seed: int | None = typer.Option(None, "--seed", help="Optional seed override (e.g. k=3 runs)"),
    results_dir: Annotated[Path, typer.Option("--results-dir", help="Results root dir")] = Path(
        "results"
    ),
) -> None:
    """Run a strategy over a dataset split."""
    exp_cfg = load_experiment_config(Path(config))
    lvl_cfg = load_levels_config(levels_path)
    pol_cfg = load_policies_config(policies_path)

    exp = exp_cfg.experiment
    target_strategies = (
        list(exp.strategies.keys())
        if strategy == "all"
        else [s.strip() for s in strategy.split(",") if s.strip()]
    )
    for strat_id in target_strategies:
        if strat_id not in exp.strategies:
            raise typer.BadParameter(f"Unknown strategy {strat_id!r}.")

    levels_by_id = {lvl.id: lvl for lvl in lvl_cfg.levels}
    for lvl in levels_by_id.values():
        if lvl.provider.lower() != "mock":
            ensure_prices_verified(lvl)

    config_hash = hash_json(
        {
            "experiment": exp_cfg.model_dump(mode="json"),
            "levels": lvl_cfg.model_dump(mode="json"),
            "policies": pol_cfg.model_dump(mode="json"),
        }
    )
    allowed_ids = check_frozen_test_guard(
        split=split,
        final=final,
        splits_path=Path(exp.splits_file),
        config_hash=config_hash,
    )

    tasks: list[Task] = []
    for ds in exp.datasets:
        jsonl = data_dir / f"{ds}.jsonl"
        if jsonl.exists():
            tasks.extend(load_tasks_jsonl(jsonl))
    if allowed_ids is not None:
        allow_set = set(allowed_ids)
        tasks = [t for t in tasks if t.id in allow_set]
    if not tasks:
        raise FileNotFoundError(f"No tasks found in {data_dir} for datasets {exp.datasets}.")

    db_dirs_map = {"bird": bird_db_dir, "bird_dev": bird_db_dir}
    sandbox_cfg = pol_cfg.verifier.get("sandbox", {})
    timeout_s = float(sandbox_cfg.get("timeout_s", 10.0))
    row_cap = int(sandbox_cfg.get("row_cap", 10000))
    oracle = SqlOracleVerifier(
        db_dir, db_dirs_by_dataset=db_dirs_map, timeout_s=timeout_s, row_cap=row_cap
    )

    dep_cfg = pol_cfg.verifier.get("deployable", {})
    sc_cfg = dep_cfg.get("self_consistency", {}) if isinstance(dep_cfg, dict) else {}
    sc_enabled = bool(sc_cfg.get("enabled", False)) if isinstance(sc_cfg, dict) else False
    sc_k = int(sc_cfg.get("k", 3)) if sc_enabled else 1
    deployable = SqlDeployableVerifier(
        db_dir,
        db_dirs_by_dataset=db_dirs_map,
        timeout_s=timeout_s,
        row_cap=row_cap,
        require_non_empty=bool(dep_cfg.get("require_non_empty", True)),
        agreement_threshold=float(sc_cfg.get("agreement_threshold", 0.66))
        if isinstance(sc_cfg, dict)
        else 0.66,
    )

    run_seed = seed if seed is not None else exp.seed
    resolved_run_id = run_id or f"{exp.name}-{split}"
    run_dir = results_dir / resolved_run_id
    cache = ResponseCache(results_dir / "cache" / "response_cache.db")
    static_cfg = pol_cfg.router.get("static")
    try:
        for strat_id in target_strategies:
            executors = create_executors_for_levels(
                levels_by_id.values(), concurrency=exp.concurrency, factory=create_executor
            )
            probe_logger = TraceLogger(run_dir)
            try:
                prior_spent = probe_logger.spent_usd(resolved_run_id, strat_id)
            finally:
                probe_logger.close()
            budget = StrictBudgetController(exp.budget, initial_spent_usd=prior_spent)
            strat_cfg = exp.strategies[strat_id]
            router = _build_router(
                strat_cfg.router,
                strat_cfg.level,
                lvl_cfg.ladder[0],
                static_cfg if isinstance(static_cfg, dict) else None,
            )
            policy = _build_policy(
                strat_cfg.policy,
                pol_cfg.policies,
                lvl_cfg.ladder,
                exp.budget.max_escalations,
            )
            driving: Verifier | None = None
            if strat_cfg.verifier == "oracle":
                driving = oracle
            elif strat_cfg.verifier == "deployable":
                driving = deployable
            elif strat_cfg.verifier != "none":
                raise ValueError(f"Unsupported verifier mode {strat_cfg.verifier!r}.")

            async def _exec_strategy(
                _strat_id: str = strat_id,
                _router: Router = router,
                _policy: EscalationPolicy = policy,
                _executors: dict[str, Any] = executors,
                _driving: Verifier | None = driving,
                _budget: StrictBudgetController = budget,
            ) -> list[Any]:
                try:
                    return await run_strategy_split(
                        tasks=tasks,
                        strategy_name=_strat_id,
                        split=split,
                        router=_router,
                        policy=_policy,
                        executors_by_provider=_executors,
                        levels_by_id=levels_by_id,
                        driving_verifier=_driving,
                        oracle_verifier=oracle,
                        budget=_budget,
                        run_dir=run_dir,
                        cache=cache,
                        run_id=resolved_run_id,
                        seed=run_seed,
                        concurrency=exp.concurrency,
                        config_hash=config_hash,
                        self_consistency_k=sc_k if _driving is deployable else 1,
                    )
                finally:
                    seen: set[int] = set()
                    for ex in _executors.values():
                        if id(ex) not in seen:
                            seen.add(id(ex))
                            aclose = getattr(ex, "aclose", None)
                            if aclose is not None:
                                await aclose()

            results = asyncio.run(_exec_strategy())
            typer.echo(f"Completed {len(results)} tasks for {strat_id} in {run_dir}.")
    finally:
        cache.close()


@app.command()
def estimate(
    config: str = typer.Option(..., "--config", help="Path to experiments.yaml"),
    levels_path: Annotated[Path, typer.Option("--levels", help="Path to levels.yaml")] = Path(
        "configs/levels.yaml"
    ),
    policies_path: Annotated[Path, typer.Option("--policies", help="Path to policies.yaml")] = Path(
        "configs/policies.yaml"
    ),
    data_dir: Annotated[Path, typer.Option("--data-dir", help="Processed JSONL data dir")] = Path(
        "data/processed"
    ),
    run_id: str | None = typer.Option(None, "--run-id", help="Optional dev run ID for token stats"),
    results_dir: Annotated[Path, typer.Option("--results-dir", help="Results root dir")] = Path(
        "results"
    ),
) -> None:
    """Estimate cost per strategy without making API calls."""
    exp_cfg = load_experiment_config(Path(config))
    lvl_cfg = load_levels_config(levels_path)
    pol_cfg = load_policies_config(policies_path)
    exp = exp_cfg.experiment

    levels_by_id = {lvl.id: lvl for lvl in lvl_cfg.levels}
    for lvl in levels_by_id.values():
        if lvl.provider.lower() != "mock":
            ensure_prices_verified(lvl)

    tasks: list[Task] = []
    for ds in exp.datasets:
        jsonl = data_dir / f"{ds}.jsonl"
        if jsonl.exists():
            tasks.extend(load_tasks_jsonl(jsonl))
    if not tasks:
        raise FileNotFoundError(f"No tasks found in {data_dir} for datasets {exp.datasets}.")

    # Use observed mean tokens from dev traces.db if available; otherwise prompt/max_output bound.
    obs_tokens: dict[str, tuple[float, float]] = {}
    if run_id is not None:
        db_path = results_dir / run_id / "traces.db"
        if db_path.exists():
            conn = sqlite3.connect(db_path)
            try:
                rows = conn.execute(
                    "SELECT level_id, AVG(tokens_in), AVG(tokens_out) "
                    "FROM attempts GROUP BY level_id"
                ).fetchall()
                obs_tokens = {str(r[0]): (float(r[1]), float(r[2])) for r in rows}
            finally:
                conn.close()

    dep_cfg = pol_cfg.verifier.get("deployable", {})
    sc_cfg = dep_cfg.get("self_consistency", {}) if isinstance(dep_cfg, dict) else {}
    sc_k = (
        int(sc_cfg.get("k", 3))
        if (isinstance(sc_cfg, dict) and bool(sc_cfg.get("enabled", False)))
        else 1
    )

    def _level_cost(t: Task, lid: str) -> float:
        lvl = levels_by_id[lid]
        if lid in obs_tokens:
            avg_in, avg_out = obs_tokens[lid]
            return compute_cost_usd(Usage(tokens_in=int(avg_in), tokens_out=int(avg_out)), lvl)
        ctx = Context(system_prompt=SYSTEM_PROMPT, task_prompt=build_task_prompt(t))
        return estimate_planned_call(lvl, ctx).max_cost_usd

    static_cfg = pol_cfg.router.get("static")
    lines = [
        "| Strategy | Tasks | Est. Min Cost ($) | Est. Max Total Cost ($) |",
        "|---|---:|---:|---:|",
    ]
    for strat_id, strat_cfg in exp.strategies.items():
        router = _build_router(
            strat_cfg.router,
            strat_cfg.level,
            lvl_cfg.ladder[0],
            static_cfg if isinstance(static_cfg, dict) else None,
        )
        pspec = pol_cfg.policies[strat_cfg.policy]
        ptype = pspec.get("type")
        raw_ladder = pspec.get("ladder", lvl_cfg.ladder)
        ladder = [str(x) for x in raw_ladder] if isinstance(raw_ladder, list) else lvl_cfg.ladder
        per_lvl_mult = 1
        if ptype == "cascade_scaffold":
            retries = pspec.get("retries_with_feedback", 1)
            bon = pspec.get("best_of_n", 3)
            per_lvl_mult = (
                1
                + (int(retries) if isinstance(retries, int) else 1)
                + (int(bon) if isinstance(bon, int) else 3)
            )
        if strat_cfg.verifier == "deployable":
            per_lvl_mult *= sc_k

        min_total = 0.0
        max_total = 0.0
        for t in tasks:
            lid = router.route(t)
            min_total += _level_cost(t, lid)
            if ptype in {"fixed", "static_route"}:
                max_total += _level_cost(t, lid) * per_lvl_mult
            else:
                start_idx = ladder.index(lid) if lid in ladder else 0
                end_idx = min(len(ladder), start_idx + 1 + exp.budget.max_escalations)
                max_total += sum(
                    _level_cost(t, step_lid) * per_lvl_mult
                    for step_lid in ladder[start_idx:end_idx]
                )
        lines.append(
            f"| {strat_id} | {len(tasks)} | {min_total / len(tasks):.6f} | {max_total:.6f} |"
        )
    l0_id, top_id = lvl_cfg.ladder[0], lvl_cfg.ladder[-1]
    c0_mean = sum(_level_cost(t, l0_id) for t in tasks) / len(tasks)
    ctop_mean = sum(_level_cost(t, top_id) for t in tasks) / len(tasks)
    be_p0 = break_even_l0_pass_rate(c0_mean, ctop_mean)
    lines.append(
        f"\nBreak-even L0 pass rate ({l0_id} vs {top_id}): "
        f"p0 > {be_p0 * 100:.1f}% (c0=${c0_mean:.6f}, c_top=${ctop_mean:.6f})"
    )
    typer.echo("\n".join(lines))


@app.command()
def report(
    run_id: str = typer.Option(..., "--run-id", help="Run ID to generate report for"),
    results_dir: Annotated[Path, typer.Option("--results-dir", help="Results root dir")] = Path(
        "results"
    ),
    data_dir: Annotated[Path, typer.Option("--data-dir", help="Processed JSONL data dir")] = Path(
        "data/processed"
    ),
    n_resamples: int = typer.Option(10000, "--bootstrap-resamples", help="Bootstrap resamples"),
) -> None:
    """Generate metrics tables and Pareto plot from traces (zero API calls)."""
    tasks_by_id: dict[str, Task] = {}
    if data_dir.exists():
        for jsonl in sorted(data_dir.glob("*.jsonl")):
            for t in load_tasks_jsonl(jsonl):
                tasks_by_id[t.id] = t
    table = generate_report(
        results_dir / run_id,
        tasks_by_id=tasks_by_id or None,
        n_resamples=n_resamples,
    )
    typer.echo(table)


@app.command()
def freeze(
    config: str = typer.Option(..., "--config", help="Path to experiments.yaml"),
    levels_path: Annotated[Path, typer.Option("--levels", help="Path to levels.yaml")] = Path(
        "configs/levels.yaml"
    ),
    policies_path: Annotated[Path, typer.Option("--policies", help="Path to policies.yaml")] = Path(
        "configs/policies.yaml"
    ),
    data_dir: Annotated[Path, typer.Option("--data-dir", help="Processed JSONL data dir")] = Path(
        "data/processed"
    ),
    dev_ratio: float = typer.Option(0.3, "--dev-ratio", help="Fraction of tasks in dev split"),
) -> None:
    """Freeze stratified dev/test splits and config hash into splits_file."""
    exp_cfg = load_experiment_config(Path(config))
    lvl_cfg = load_levels_config(levels_path)
    pol_cfg = load_policies_config(policies_path)
    exp = exp_cfg.experiment

    config_hash = hash_json(
        {
            "experiment": exp_cfg.model_dump(mode="json"),
            "levels": lvl_cfg.model_dump(mode="json"),
            "policies": pol_cfg.model_dump(mode="json"),
        }
    )

    tasks: list[Task] = []
    for ds in exp.datasets:
        jsonl = data_dir / f"{ds}.jsonl"
        if jsonl.exists():
            tasks.extend(load_tasks_jsonl(jsonl))
    if not tasks:
        raise FileNotFoundError(f"No tasks found in {data_dir} for datasets {exp.datasets}.")

    rng = random.Random(exp.seed)
    by_diff: dict[str, list[str]] = defaultdict(list)
    for t in tasks:
        by_diff[t.difficulty].append(t.id)

    dev_ids: list[str] = []
    test_ids: list[str] = []
    for diff in sorted(by_diff):
        ids = list(by_diff[diff])
        rng.shuffle(ids)
        n_dev = max(1, int(round(len(ids) * dev_ratio))) if len(ids) > 1 else 0
        dev_ids.extend(ids[:n_dev])
        test_ids.extend(ids[n_dev:])

    splits_path = Path(exp.splits_file)
    splits_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "config_hash": config_hash,
        "seed": exp.seed,
        "dev": dev_ids,
        "test": test_ids,
    }
    splits_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    typer.echo(
        f"Frozen {len(dev_ids)} dev and {len(test_ids)} test tasks in {splits_path} "
        f"(config_hash={config_hash[:12]})."
    )


@app.command(name="prepare-data")
def prepare_data(
    raw_dir: Annotated[Path, typer.Option("--raw-dir", help="Raw datasets root")] = Path(
        "data/raw"
    ),
    out_dir: Annotated[Path, typer.Option("--out-dir", help="Output JSONL dir")] = Path(
        "data/processed"
    ),
    db_dir: Annotated[Path, typer.Option("--db-dir", help="SQLite databases root")] = Path(
        "data/raw/spider/database"
    ),
) -> None:
    """Prepare Spider/BIRD datasets and the custom held-out SQLite benchmark."""
    spider_raw = raw_dir / "spider"
    bird_raw = raw_dir / "bird"
    has_spider = (spider_raw / "dev.json").exists() and (spider_raw / "tables.json").exists()
    has_bird = (bird_raw / "dev.json").exists() and (bird_raw / "dev_tables.json").exists()
    custom_tasks = prepare_custom_heldout(db_dir, out_dir / "custom_heldout.jsonl")
    typer.echo(f"Prepared {len(custom_tasks)} custom held-out tasks in {out_dir}.")
    if has_spider:
        tasks = prepare_spider(spider_raw, out_dir / "spider_dev.jsonl")
        typer.echo(f"Prepared {len(tasks)} Spider dev tasks.")
    if has_bird:
        tasks = prepare_bird(bird_raw, out_dir / "bird_dev.jsonl")
        typer.echo(f"Prepared {len(tasks)} BIRD dev tasks.")
    if not has_spider and not has_bird:
        typer.echo(
            "Spider/BIRD raw files not found (only custom held-out built). "
            "See src/aec/data/README.md for download instructions."
        )


if __name__ == "__main__":
    app()
