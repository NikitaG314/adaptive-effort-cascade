import asyncio
import json
import re
import subprocess
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from aec.budget import BudgetController
from aec.cache import ResponseCache, hash_json, make_cache_key
from aec.executor.base import Executor
from aec.models import (
    Attempt,
    Context,
    LevelConfig,
    State,
    Task,
    TaskResult,
    VerifierResult,
)
from aec.policy.base import EscalationPolicy
from aec.router.base import Router
from aec.trace import TraceLogger, TraceRecord
from aec.verifier.base import Verifier
from aec.verifier.sql_deployable import SqlDeployableVerifier

SYSTEM_PROMPT = (
    "You are an expert SQLite assistant. Return ONLY a single valid SQLite SELECT or WITH query "
    "that answers the question against the provided schema, with no explanation."
)

FinalStatus = Literal["passed", "failed", "blocked", "budget_exceeded"]


def extract_sql_and_confidence(raw_output: str) -> tuple[str, float | None]:
    """Extract SQL and optional verbalized confidence [0, 1] from JSON or text output."""
    text = raw_output.strip()
    if text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict) and "sql" in obj:
                conf = obj.get("confidence")
                parsed_conf = float(conf) if isinstance(conf, int | float) else None
                return str(obj["sql"]).strip(), parsed_conf
        except json.JSONDecodeError:
            pass
    m = re.search(r"CONFIDENCE:\s*([01](?:\.\d+)?)", text, flags=re.IGNORECASE)
    if m:
        conf_val = float(m.group(1))
        cleaned = re.sub(r"CONFIDENCE:\s*[01](?:\.\d+)?", "", text, flags=re.IGNORECASE).strip()
        return cleaned, conf_val
    return raw_output, None


def build_task_prompt(task: Task) -> str:
    return f"Database: {task.db_id}\nSchema:\n{task.schema_text}\n\nQuestion:\n{task.question}"


def get_git_commit() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def check_frozen_test_guard(
    *,
    split: str,
    final: bool,
    splits_path: Path,
    config_hash: str,
) -> list[str] | None:
    """Enforce AGENTS.md rule 8: test split requires --final and matching config_hash."""
    if split != "test":
        if splits_path.exists():
            data = json.loads(splits_path.read_text(encoding="utf-8"))
            dev_ids = data.get(split)
            return [str(x) for x in dev_ids] if isinstance(dev_ids, list) else None
        return None

    if not final:
        raise PermissionError("Refusing --split test without --final flag (AGENTS.md rule 8).")
    if not splits_path.exists():
        raise FileNotFoundError(
            f"Frozen splits file {splits_path} not found. Run `aec freeze` before `--split test`."
        )
    data = json.loads(splits_path.read_text(encoding="utf-8"))
    frozen_hash = data.get("config_hash")
    if frozen_hash != config_hash:
        raise PermissionError(
            "Config hash mismatch for frozen test split: "
            f"expected {frozen_hash}, got {config_hash}."
        )
    test_ids = data.get("test")
    if not isinstance(test_ids, list):
        raise ValueError(f"Invalid 'test' task list in {splits_path}.")
    return [str(x) for x in test_ids]


async def solve_task(
    *,
    task: Task,
    strategy_name: str,
    router: Router,
    policy: EscalationPolicy,
    executors_by_provider: dict[str, Executor],
    levels_by_id: dict[str, LevelConfig],
    driving_verifier: Verifier | None,
    oracle_verifier: Verifier | None,
    budget: BudgetController,
    logger: TraceLogger,
    cache: ResponseCache | None,
    run_id: str,
    seed: int,
    config_hash: str,
    git_commit: str,
    self_consistency_k: int = 1,
) -> TaskResult:
    """Execute the core solve loop per ARCHITECTURE.md section 1."""
    level_id = router.route(task)
    attempts: list[Attempt] = []
    verifier_results: list[VerifierResult] = []
    level_counts: Counter[str] = Counter()
    spent_usd = 0.0
    total_latency_ms = 0
    escalations = 0
    feedback: str | None = None
    t_start = time.monotonic()
    pending_best_of_n = 0

    step = 0
    while True:
        level = levels_by_id[level_id]
        executor = executors_by_provider[level.provider]
        context = Context(
            system_prompt=SYSTEM_PROMPT,
            task_prompt=build_task_prompt(task),
            feedback_block=feedback,
        )
        prompt_hash = hash_json(
            {
                "sys": context.system_prompt,
                "usr": context.task_prompt,
                "fb": context.feedback_block,
            }
        )
        cache_key = make_cache_key(
            task_id=task.id,
            level_id=level.id,
            prompt_hash=prompt_hash,
            attempt_index=level_counts[level.id],
            seed=seed,
            request_params=level.request_params,
        )
        level_counts[level.id] += 1

        cached = cache.get(cache_key) if cache is not None else None
        if cached is not None:
            attempt = cached.model_copy(update={"step": step})
            cache_hit = True
        else:
            elapsed_s = time.monotonic() - t_start
            state = State(
                task=task,
                level_id=level_id,
                attempts=list(attempts),
                verifier_results=list(verifier_results),
                spent_usd=spent_usd,
                elapsed_s=elapsed_s,
                escalations=escalations,
            )
            planned = executor.estimate(task, level, context)
            if not budget.authorize(state, planned):
                last_out = attempts[-1].output if attempts else None
                oracle_ok = (
                    oracle_verifier.check(task, last_out).passed
                    if (oracle_verifier is not None and last_out is not None)
                    else False
                    if oracle_verifier is not None
                    else None
                )
                if attempts:
                    logger.mark_task_final(
                        run_id=run_id,
                        task_id=task.id,
                        strategy=strategy_name,
                        step=attempts[-1].step,
                        final_status="budget_exceeded",
                        oracle_correct=oracle_ok,
                    )
                else:
                    logger.log(
                        TraceRecord(
                            run_id=run_id,
                            task_id=task.id,
                            strategy=strategy_name,
                            seed=seed,
                            step=0,
                            level_id=level.id,
                            model=level.model,
                            request_params_hash=hash_json(level.request_params),
                            tokens_in=0,
                            tokens_out=0,
                            tokens_thinking=0,
                            cache_read=0,
                            cache_write=0,
                            cost_usd=0.0,
                            latency_ms=0,
                            verifier_passed=False,
                            verifier_signal="exec_error",
                            verifier_detail="budget_exceeded_before_first_attempt",
                            action="stop",
                            escalation_reason="budget_exceeded",
                            final_status="budget_exceeded",
                            oracle_correct=oracle_ok,
                            cache_hit=False,
                            config_hash=config_hash,
                            git_commit=git_commit,
                            price_as_of=str(level.price_as_of),
                        )
                    )
                return TaskResult(
                    task_id=task.id,
                    strategy=strategy_name,
                    final_status="budget_exceeded",
                    final_output=last_out,
                    oracle_correct=oracle_ok,
                    total_cost_usd=spent_usd,
                    total_latency_ms=total_latency_ms,
                    n_attempts=len(attempts),
                    escalations=escalations,
                    final_level_id=attempts[-1].level_id if attempts else level_id,
                )

            attempt = await executor.run(task, level, context, step=step)
            cache_hit = False
            budget.record(attempt.cost_usd)
            if cache is not None:
                cache.put(cache_key, attempt)

        extracted_sql, parsed_conf = extract_sql_and_confidence(attempt.output)
        if parsed_conf is not None and attempt.verbalized_confidence is None:
            attempt = attempt.model_copy(
                update={"output": extracted_sql, "verbalized_confidence": parsed_conf}
            )
        elif extracted_sql != attempt.output:
            attempt = attempt.model_copy(update={"output": extracted_sql})

        attempts.append(attempt)
        spent_usd += attempt.cost_usd
        total_latency_ms += attempt.latency_ms

        if driving_verifier is not None:
            v_res = driving_verifier.check(task, attempt.output)
        else:
            v_res = VerifierResult(passed=True, signal="ok", detail="no_verifier")

        # Self-consistency: log primary sample, then run K-1 extra billed/traced samples.
        primary_step = step
        sc_ran = False
        if (
            isinstance(driving_verifier, SqlDeployableVerifier)
            and self_consistency_k > 1
            and v_res.passed
        ):
            sc_ran = True
            logger.log(
                TraceRecord(
                    run_id=run_id,
                    task_id=task.id,
                    strategy=strategy_name,
                    seed=seed,
                    step=primary_step,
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
                    verifier_passed=True,
                    verifier_signal="ok",
                    verifier_detail="self_consistency_primary",
                    action="best_of_n",
                    escalation_reason="self_consistency",
                    verbalized_confidence=attempt.verbalized_confidence,
                    final_status=None,
                    oracle_correct=None,
                    cache_hit=cache_hit,
                    config_hash=config_hash,
                    git_commit=git_commit,
                    price_as_of=str(level.price_as_of),
                )
            )
            sc_outputs = [attempt.output]
            last_sc_att = attempt
            last_sc_hit = cache_hit
            pending_unlogged = False
            for _ in range(self_consistency_k - 1):
                sc_state = State(
                    task=task,
                    level_id=level_id,
                    attempts=list(attempts),
                    verifier_results=list(verifier_results) + [v_res],
                    spent_usd=spent_usd,
                    elapsed_s=time.monotonic() - t_start,
                    escalations=escalations,
                )
                if not budget.authorize(sc_state, executor.estimate(task, level, context)):
                    break
                if pending_unlogged:
                    logger.log(
                        TraceRecord(
                            run_id=run_id,
                            task_id=task.id,
                            strategy=strategy_name,
                            seed=seed,
                            step=last_sc_att.step,
                            level_id=level.id,
                            model=level.model,
                            request_params_hash=hash_json(level.request_params),
                            tokens_in=last_sc_att.usage.tokens_in,
                            tokens_out=last_sc_att.usage.tokens_out,
                            tokens_thinking=last_sc_att.usage.tokens_thinking,
                            cache_read=last_sc_att.usage.cache_read,
                            cache_write=last_sc_att.usage.cache_write,
                            cost_usd=last_sc_att.cost_usd,
                            latency_ms=last_sc_att.latency_ms,
                            verifier_passed=True,
                            verifier_signal="ok",
                            verifier_detail="self_consistency_sample",
                            action="best_of_n",
                            escalation_reason="self_consistency",
                            verbalized_confidence=last_sc_att.verbalized_confidence,
                            final_status=None,
                            oracle_correct=None,
                            cache_hit=last_sc_hit,
                            config_hash=config_hash,
                            git_commit=git_commit,
                            price_as_of=str(level.price_as_of),
                        )
                    )
                sc_key = make_cache_key(
                    task_id=task.id,
                    level_id=level.id,
                    prompt_hash=prompt_hash,
                    attempt_index=level_counts[level.id],
                    seed=seed,
                    request_params=level.request_params,
                )
                level_counts[level.id] += 1
                sc_cached = cache.get(sc_key) if cache is not None else None
                step += 1
                if sc_cached is not None:
                    sc_att = sc_cached.model_copy(update={"step": step})
                    sc_hit = True
                else:
                    sc_att = await executor.run(task, level, context, step=step)
                    sc_hit = False
                    budget.record(sc_att.cost_usd)
                    if cache is not None:
                        cache.put(sc_key, sc_att)
                sc_sql, _ = extract_sql_and_confidence(sc_att.output)
                sc_att = sc_att.model_copy(update={"output": sc_sql})
                attempts.append(sc_att)
                spent_usd += sc_att.cost_usd
                total_latency_ms += sc_att.latency_ms
                sc_outputs.append(sc_att.output)
                last_sc_att = sc_att
                last_sc_hit = sc_hit
                pending_unlogged = True
                verifier_results.append(v_res)
            v_res, chosen_sql = driving_verifier.check_consistency(task, sc_outputs)
            attempt = last_sc_att.model_copy(update={"output": chosen_sql})
            cache_hit = last_sc_hit

        verifier_results.append(v_res)

        next_state = State(
            task=task,
            level_id=level_id,
            attempts=list(attempts),
            verifier_results=list(verifier_results),
            spent_usd=spent_usd,
            elapsed_s=time.monotonic() - t_start,
            escalations=escalations,
        )

        final_status: FinalStatus | None = None
        if driving_verifier is not None and v_res.passed:
            action_kind = "stop"
            action_reason = "passed"
            next_level_id: str | None = None
            next_feedback: str | None = None
            final_status = "passed"
        elif pending_best_of_n > 1:
            pending_best_of_n -= 1
            action_kind = "best_of_n"
            action_reason = "best_of_n_sample"
            next_level_id = level_id
            next_feedback = feedback
        elif driving_verifier is None:
            pending_best_of_n = 0
            act = policy.next(next_state)
            action_kind = act.kind
            action_reason = act.reason
            next_level_id = act.level_id
            next_feedback = act.feedback
            if act.kind == "stop":
                final_status = "blocked" if act.reason == "blocked" else "passed"
        else:
            pending_best_of_n = 0
            act = policy.next(next_state)
            action_kind = act.kind
            action_reason = act.reason
            next_level_id = act.level_id
            next_feedback = act.feedback
            if act.kind == "stop":
                final_status = "blocked" if act.reason == "blocked" else "failed"

        oracle_ok_final: bool | None = None
        if final_status is not None and oracle_verifier is not None:
            if driving_verifier is oracle_verifier:
                oracle_ok_final = v_res.passed
            else:
                oracle_ok_final = oracle_verifier.check(task, attempt.output).passed

        logger.log(
            TraceRecord(
                run_id=run_id,
                task_id=task.id,
                strategy=strategy_name,
                seed=seed,
                step=step if not sc_ran else last_sc_att.step,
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
                action=action_kind,
                escalation_reason=action_reason if action_kind != "stop" else None,
                verbalized_confidence=attempt.verbalized_confidence,
                final_status=final_status,
                oracle_correct=oracle_ok_final,
                cache_hit=cache_hit,
                config_hash=config_hash,
                git_commit=git_commit,
                price_as_of=str(level.price_as_of),
            )
        )

        if final_status is not None:
            return TaskResult(
                task_id=task.id,
                strategy=strategy_name,
                final_status=final_status,
                final_output=attempt.output,
                oracle_correct=oracle_ok_final,
                total_cost_usd=spent_usd,
                total_latency_ms=total_latency_ms,
                n_attempts=len(attempts),
                escalations=escalations,
                final_level_id=level.id,
            )

        if action_kind == "escalate":
            if next_level_id is None:
                raise ValueError("Escalate action missing target level_id.")
            level_id = next_level_id
            feedback = next_feedback
            escalations += 1
        elif action_kind == "retry":
            feedback = next_feedback
        elif action_kind == "best_of_n":
            if pending_best_of_n == 0:
                pending_best_of_n = act.n or 3
            feedback = next_feedback
        else:
            raise ValueError(f"Unsupported action kind in solve_task: {action_kind!r}")

        step += 1


async def run_strategy_split(
    *,
    tasks: list[Task],
    strategy_name: str,
    split: str,
    router: Router,
    policy: EscalationPolicy,
    executors_by_provider: dict[str, Executor],
    levels_by_id: dict[str, LevelConfig],
    driving_verifier: Verifier | None,
    oracle_verifier: Verifier | None,
    budget: BudgetController,
    run_dir: Path,
    cache: ResponseCache | None,
    run_id: str,
    seed: int,
    concurrency: int,
    config_hash: str,
    self_consistency_k: int = 1,
) -> list[TaskResult]:
    """Run a strategy over tasks with bounded concurrency, resumability, and manifest writing."""
    run_dir.mkdir(parents=True, exist_ok=True)
    git_commit = get_git_commit()
    split_hash = hash_json([t.id for t in tasks])
    price_dates = sorted({str(lvl.price_as_of) for lvl in levels_by_id.values()})

    manifest_path = run_dir / "manifest.json"
    manifest: dict[str, Any] = {}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    strategies_logged = list(manifest.get("strategies", []))
    if strategy_name not in strategies_logged:
        strategies_logged.append(strategy_name)
    manifest.update(
        {
            "run_id": run_id,
            "split": split,
            "strategies": strategies_logged,
            "config_hash": config_hash,
            "split_hash": split_hash,
            "git_commit": git_commit,
            "price_as_of": price_dates,
            "updated_at": datetime.now(UTC).isoformat(),
        }
    )
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    logger = TraceLogger(run_dir)
    try:
        done_ids = logger.completed_tasks(run_id, strategy_name)
        pending = [t for t in tasks if t.id not in done_ids]
        sem = asyncio.Semaphore(concurrency)

        async def _worker(t: Task) -> TaskResult:
            async with sem:
                return await solve_task(
                    task=t,
                    strategy_name=strategy_name,
                    router=router,
                    policy=policy,
                    executors_by_provider=executors_by_provider,
                    levels_by_id=levels_by_id,
                    driving_verifier=driving_verifier,
                    oracle_verifier=oracle_verifier,
                    budget=budget,
                    logger=logger,
                    cache=cache,
                    run_id=run_id,
                    seed=seed,
                    config_hash=config_hash,
                    git_commit=git_commit,
                    self_consistency_k=self_consistency_k,
                )

        return list(await asyncio.gather(*(_worker(t) for t in pending)))
    finally:
        logger.close()
