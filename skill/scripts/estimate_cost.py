"""Standalone script: summarize cost, wasted spend, and accuracy from a traces.jsonl file."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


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

    by_strat: dict[str, list[tuple[float, float, int]]] = defaultdict(list)
    for (strat, _tid), attempts in by_strat_task.items():
        task_cost = sum(float(a["cost_usd"]) for a in attempts)
        wasted = sum(
            float(a["cost_usd"])
            for a in attempts
            if a.get("final_status") is None
            and a.get("action") in {"escalate", "retry", "best_of_n"}
        )
        correct = 1 if any(a.get("oracle_correct") is True for a in attempts) else 0
        by_strat[strat].append((task_cost, wasted, correct))

    rows: list[dict[str, Any]] = []
    for strat in sorted(by_strat):
        items = by_strat[strat]
        n = len(items)
        rows.append(
            {
                "strategy": strat,
                "tasks": n,
                "accuracy": sum(x[2] for x in items) / n,
                "mean_cost_usd": sum(x[0] for x in items) / n,
                "total_cost_usd": sum(x[0] for x in items),
                "mean_wasted_usd": sum(x[1] for x in items) / n,
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize cost and accuracy from traces.jsonl.")
    parser.add_argument("traces_jsonl", type=Path, help="Path to traces.jsonl")
    args = parser.parse_args()

    rows = summarize_traces(args.traces_jsonl)
    print(
        "| Strategy | Tasks | Accuracy | Mean Cost ($) | Total Cost ($) | Mean Wasted ($) |\n"
        "|---|---:|---:|---:|---:|---:|"
    )
    for r in rows:
        print(
            f"| {r['strategy']} | {r['tasks']} | {r['accuracy'] * 100:.1f}% | "
            f"{r['mean_cost_usd']:.6f} | {r['total_cost_usd']:.6f} | "
            f"{r['mean_wasted_usd']:.6f} |"
        )


if __name__ == "__main__":
    main()
