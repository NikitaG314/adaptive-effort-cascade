import sqlite3
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from aec.models import Task
from aec.stats import bootstrap_ci

_TASK_AGG_SQL = """
WITH task_rollup AS (
    SELECT
        strategy,
        task_id,
        SUM(cost_usd) AS task_cost,
        SUM(latency_ms) AS task_latency,
        COUNT(*) AS n_attempts,
        SUM(CASE WHEN action = 'escalate' THEN 1 ELSE 0 END) AS n_escalations,
        SUM(CASE WHEN action = 'escalate' THEN cost_usd ELSE 0.0 END) AS wasted_cost,
        MAX(
            CASE WHEN final_status IS NOT NULL THEN COALESCE(oracle_correct, 0) ELSE 0 END
        ) AS correct,
        MAX(CASE WHEN final_status IS NOT NULL THEN level_id ELSE '' END) AS final_level
    FROM attempts
    GROUP BY strategy, task_id
)
SELECT
    strategy,
    task_id,
    task_cost,
    task_latency,
    n_attempts,
    n_escalations,
    wasted_cost,
    correct,
    final_level
FROM task_rollup
ORDER BY strategy, task_id;
"""


def _fmt_ci(est: float, lo: float, hi: float, *, scale: float = 1.0, decimals: int = 1) -> str:
    return f"{est * scale:.{decimals}f} [{lo * scale:.{decimals}f}, {hi * scale:.{decimals}f}]"


def generate_report(
    run_dir: Path,
    *,
    tasks_by_id: dict[str, Task] | None = None,
    n_resamples: int = 1000,
    seed: int = 1234,
) -> str:
    """Generate metrics with CIs, funnel, per-difficulty table, and Pareto plot."""
    db_path = run_dir / "traces.db"
    if not db_path.exists():
        raise FileNotFoundError(f"Trace database not found at {db_path}")

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(_TASK_AGG_SQL).fetchall()
    finally:
        conn.close()

    if not rows:
        raise ValueError(f"No trace rows found in {db_path}")

    by_strat: dict[str, list[tuple[str, float, float, int, int, float, int, str]]] = defaultdict(
        list
    )
    for strat, tid, cost, lat, n_att, n_esc, wasted, corr, flvl in rows:
        by_strat[str(strat)].append(
            (
                str(tid),
                float(cost),
                float(lat),
                int(n_att),
                int(n_esc),
                float(wasted),
                int(corr),
                str(flvl),
            )
        )

    sections: list[str] = []

    # 1. Main metrics table with 95% CIs
    lines = [
        "## Strategy Metrics (95% Bootstrap CI)\n",
        "| Strategy | Tasks | Accuracy (%) | Mean Cost ($) | Wasted Spend ($) | "
        "p95 Latency (ms) | Escalation Rate (%) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    pareto_pts: list[tuple[str, float, float]] = []
    for strat in sorted(by_strat):
        items = by_strat[strat]
        accs = [it[6] for it in items]
        costs = [it[1] for it in items]
        wasted = [it[5] for it in items]
        lats = [it[2] for it in items]
        escs = [1 if it[4] > 0 else 0 for it in items]

        acc_ci = bootstrap_ci(accs, stat="mean", n_resamples=n_resamples, seed=seed)
        cost_ci = bootstrap_ci(costs, stat="mean", n_resamples=n_resamples, seed=seed)
        waste_ci = bootstrap_ci(wasted, stat="mean", n_resamples=n_resamples, seed=seed)
        lat_ci = bootstrap_ci(lats, stat="p95", n_resamples=n_resamples, seed=seed)
        esc_ci = bootstrap_ci(escs, stat="mean", n_resamples=n_resamples, seed=seed)

        pareto_pts.append((strat, cost_ci.estimate, acc_ci.estimate * 100.0))
        lines.append(
            f"| {strat} | {len(items)} | "
            f"{_fmt_ci(acc_ci.estimate, acc_ci.ci_low, acc_ci.ci_high, scale=100.0, decimals=1)} | "
            f"{_fmt_ci(cost_ci.estimate, cost_ci.ci_low, cost_ci.ci_high, decimals=6)} | "
            f"{_fmt_ci(waste_ci.estimate, waste_ci.ci_low, waste_ci.ci_high, decimals=6)} | "
            f"{_fmt_ci(lat_ci.estimate, lat_ci.ci_low, lat_ci.ci_high, decimals=1)} | "
            f"{_fmt_ci(esc_ci.estimate, esc_ci.ci_low, esc_ci.ci_high, scale=100.0, decimals=1)} |"
        )
    sections.append("\n".join(lines))

    # 2. Escalation funnel (final level distribution)
    all_levels = sorted({it[7] for items in by_strat.values() for it in items if it[7]})
    if all_levels:
        f_lines = [
            "\n## Escalation Funnel (Final Level Share)\n",
            "| Strategy | " + " | ".join(all_levels) + " |",
            "|---|" + "|".join("---:" for _ in all_levels) + "|",
        ]
        for strat in sorted(by_strat):
            items = by_strat[strat]
            n = len(items)
            counts = {lvl: sum(1 for it in items if it[7] == lvl) for lvl in all_levels}
            cells = [f"{counts[lvl]} ({100.0 * counts[lvl] / n:.1f}%)" for lvl in all_levels]
            f_lines.append(f"| {strat} | " + " | ".join(cells) + " |")
        sections.append("\n".join(f_lines))

    # 3. Per-difficulty breakdown (when task metadata is available)
    if tasks_by_id:
        d_lines = [
            "\n## Per-Difficulty Breakdown\n",
            "| Strategy | Difficulty | Tasks | Accuracy (%) | Mean Cost ($) |",
            "|---|---|---:|---:|---:|",
        ]
        for strat in sorted(by_strat):
            by_diff: dict[str, list[tuple[int, float]]] = defaultdict(list)
            for it in by_strat[strat]:
                task = tasks_by_id.get(it[0])
                diff = task.difficulty if task is not None else "unknown"
                by_diff[diff].append((it[6], it[1]))
            for diff in sorted(by_diff):
                d_items = by_diff[diff]
                d_acc = 100.0 * sum(x[0] for x in d_items) / len(d_items)
                d_cost = sum(x[1] for x in d_items) / len(d_items)
                d_lines.append(
                    f"| {strat} | {diff} | {len(d_items)} | {d_acc:.1f}% | {d_cost:.6f} |"
                )
        sections.append("\n".join(d_lines))

    # 4. Pareto plot (Mean Cost vs Accuracy)
    fig, ax = plt.subplots(figsize=(7, 4.5))
    xs = [p[1] for p in pareto_pts]
    ys = [p[2] for p in pareto_pts]
    ax.scatter(xs, ys)
    for label, x, y in pareto_pts:
        ax.annotate(label, (x, y), textcoords="offset points", xytext=(5, 4), fontsize=9)
    ax.set_xlabel("Mean Cost per Task (USD)")
    ax.set_ylabel("Oracle Accuracy (%)")
    ax.set_title("Cost vs. Accuracy (Pareto)")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(run_dir / "pareto.png", dpi=150)
    plt.close(fig)

    report_text = "\n".join(sections) + "\n"
    (run_dir / "summary.md").write_text(report_text, encoding="utf-8")
    return report_text


def generate_summary_table(run_dir: Path) -> str:
    """Backward-compatible wrapper returning the full Markdown report."""
    return generate_report(run_dir)
