"""Standalone script: summarize cost, latency, flips, and accuracy from traces.jsonl."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


def _percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    k = (len(ordered) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def summarize_traces(jsonl_path: Path) -> list[dict[str, Any]]:
    by_step: dict[tuple[str, str, int], dict[str, Any]] = {}
    with jsonl_path.open("r", encoding="utf-8") as f:
        for idx, line in enumerate(f):
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            step = int(rec.get("step", idx))
            by_step[(str(rec["strategy"]), str(rec["task_id"]), step)] = rec

    by_strat_task: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for (strat, tid, _step), rec in sorted(by_step.items()):
        by_strat_task[(strat, tid)].append(rec)

    by_strat: dict[str, list[tuple[float, float, float, int, int, int]]] = defaultdict(list)
    for (strat, _tid), attempts in by_strat_task.items():
        task_cost = sum(
            float(a["cost_usd"]) + float(a.get("verifier_cost_usd", 0.0)) for a in attempts
        )
        wasted = sum(
            float(a["cost_usd"]) + float(a.get("verifier_cost_usd", 0.0))
            for a in attempts
            if a.get("final_status") is None
            and a.get("action") in {"escalate", "retry", "best_of_n"}
        )
        task_latency = sum(
            float(a.get("latency_ms", 0)) + float(a.get("verifier_latency_ms", 0)) for a in attempts
        )
        # Score final attempt (not any()) so harmful flips are not hidden.
        terminal = [a for a in attempts if a.get("final_status") is not None]
        final = terminal[-1] if terminal else attempts[-1]
        correct = 1 if final.get("oracle_correct") is True else 0
        escalated = 1 if any(a.get("action") == "escalate" for a in attempts) else 0
        harmful_flip = (
            1
            if (len(attempts) > 1 and attempts[0].get("oracle_correct") is True and not correct)
            else 0
        )
        by_strat[strat].append((task_cost, wasted, task_latency, correct, escalated, harmful_flip))

    rows: list[dict[str, Any]] = []
    for strat in sorted(by_strat):
        items = by_strat[strat]
        n = len(items)
        rows.append(
            {
                "strategy": strat,
                "tasks": n,
                "accuracy": sum(x[3] for x in items) / n,
                "mean_cost_usd": sum(x[0] for x in items) / n,
                "total_cost_usd": sum(x[0] for x in items),
                "mean_wasted_usd": sum(x[1] for x in items) / n,
                "p95_latency_ms": _percentile([x[2] for x in items], 0.95),
                "escalation_rate": sum(x[4] for x in items) / n,
                "harmful_flip_rate": sum(x[5] for x in items) / n,
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize cost and accuracy from traces.jsonl.")
    parser.add_argument("traces_jsonl", type=Path, help="Path to traces.jsonl")
    args = parser.parse_args()

    rows = summarize_traces(args.traces_jsonl)
    print(
        "| Strategy | Tasks | Accuracy | Mean Cost ($) | Total Cost ($) | Mean Wasted ($) "
        "| p95 Lat (ms) | Esc Rate | Harmful Flips |\n"
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|"
    )
    for r in rows:
        print(
            f"| {r['strategy']} | {r['tasks']} | {r['accuracy'] * 100:.1f}% | "
            f"{r['mean_cost_usd']:.6f} | {r['total_cost_usd']:.6f} | "
            f"{r['mean_wasted_usd']:.6f} | {r['p95_latency_ms']:.0f} | "
            f"{r['escalation_rate'] * 100:.1f}% | {r['harmful_flip_rate'] * 100:.1f}% |"
        )


if __name__ == "__main__":
    main()
