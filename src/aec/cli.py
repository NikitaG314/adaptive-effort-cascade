import asyncio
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
from aec.cost import ensure_prices_verified
from aec.data.loaders import load_tasks_jsonl, prepare_bird, prepare_spider
from aec.executor.factory import create_executor
from aec.harness import check_frozen_test_guard, run_strategy_split
from aec.models import Task
from aec.policy.base import EscalationPolicy
from aec.policy.cascade import CascadePolicy, FixedPolicy
from aec.policy.scaffolding import CascadeScaffoldPolicy
from aec.policy.selfescalate import SelfEscalatePolicy
from aec.report import generate_summary_table
from aec.router.base import Router
from aec.router.fixed import FixedRouter
from aec.router.static import StaticRouter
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
    db_dir: Annotated[Path, typer.Option("--db-dir", help="SQLite databases root")] = Path(
        "data/raw/spider/database"
    ),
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

    budget = StrictBudgetController(exp.budget)
    sandbox_cfg = pol_cfg.verifier.get("sandbox", {})
    timeout_s = float(sandbox_cfg.get("timeout_s", 10.0))
    row_cap = int(sandbox_cfg.get("row_cap", 10000))
    oracle = SqlOracleVerifier(db_dir, timeout_s=timeout_s, row_cap=row_cap)

    dep_cfg = pol_cfg.verifier.get("deployable", {})
    sc_cfg = dep_cfg.get("self_consistency", {}) if isinstance(dep_cfg, dict) else {}
    sc_enabled = bool(sc_cfg.get("enabled", False)) if isinstance(sc_cfg, dict) else False
    sc_k = int(sc_cfg.get("k", 3)) if sc_enabled else 1
    deployable = SqlDeployableVerifier(
        db_dir,
        timeout_s=timeout_s,
        row_cap=row_cap,
        require_non_empty=bool(dep_cfg.get("require_non_empty", True)),
        agreement_threshold=float(sc_cfg.get("agreement_threshold", 0.67))
        if isinstance(sc_cfg, dict)
        else 0.67,
    )

    providers = {lvl.provider for lvl in levels_by_id.values()}
    executors = {p: create_executor(p, concurrency=exp.concurrency) for p in providers}

    resolved_run_id = run_id or f"{exp.name}-{split}"
    run_dir = results_dir / resolved_run_id
    cache = ResponseCache(results_dir / "cache" / "response_cache.db")
    static_cfg = pol_cfg.router.get("static")
    try:
        for strat_id in target_strategies:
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

            results = asyncio.run(
                run_strategy_split(
                    tasks=tasks,
                    strategy_name=strat_id,
                    split=split,
                    router=router,
                    policy=policy,
                    executors_by_provider=executors,
                    levels_by_id=levels_by_id,
                    driving_verifier=driving,
                    oracle_verifier=oracle,
                    budget=budget,
                    run_dir=run_dir,
                    cache=cache,
                    run_id=resolved_run_id,
                    seed=exp.seed,
                    concurrency=exp.concurrency,
                    config_hash=config_hash,
                    self_consistency_k=sc_k if driving is deployable else 1,
                )
            )
            typer.echo(f"Completed {len(results)} tasks for {strat_id} in {run_dir}.")
    finally:
        cache.close()


@app.command()
def estimate(
    config: str = typer.Option(..., "--config", help="Path to experiments.yaml"),
) -> None:
    """Estimate cost per strategy without making API calls."""
    raise typer.Exit(code=0)


@app.command()
def report(
    run_id: str = typer.Option(..., "--run-id", help="Run ID to generate report for"),
    results_dir: Annotated[Path, typer.Option("--results-dir", help="Results root dir")] = Path(
        "results"
    ),
) -> None:
    """Generate metrics tables and Pareto plot from traces."""
    table = generate_summary_table(results_dir / run_id)
    typer.echo(table)


@app.command()
def freeze(
    config: str = typer.Option(..., "--config", help="Path to experiments.yaml"),
) -> None:
    """Freeze test split and config hash into data/splits.json."""
    raise typer.Exit(code=0)


@app.command(name="prepare-data")
def prepare_data(
    raw_dir: Annotated[Path, typer.Option("--raw-dir", help="Raw datasets root")] = Path(
        "data/raw"
    ),
    out_dir: Annotated[Path, typer.Option("--out-dir", help="Output JSONL dir")] = Path(
        "data/processed"
    ),
) -> None:
    """Prepare Spider/BIRD datasets and splits."""
    spider_raw = raw_dir / "spider"
    bird_raw = raw_dir / "bird"
    ran = False
    if spider_raw.exists():
        tasks = prepare_spider(spider_raw, out_dir / "spider_dev.jsonl")
        typer.echo(f"Prepared {len(tasks)} Spider dev tasks.")
        ran = True
    if bird_raw.exists():
        tasks = prepare_bird(bird_raw, out_dir / "bird_dev.jsonl")
        typer.echo(f"Prepared {len(tasks)} BIRD dev tasks.")
        ran = True
    if not ran:
        typer.echo("No raw datasets found. See src/aec/data/README.md for download instructions.")


if __name__ == "__main__":
    app()
