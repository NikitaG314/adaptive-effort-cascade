import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from aec.cost import break_even_l0_pass_rate
from aec.models import Task
from aec.stats import (
    bootstrap_ci,
    compute_auroc,
    holm_correction,
    mcnemar_exact,
    non_inferiority_test,
    paired_bootstrap_cost_reduction,
    paired_bootstrap_diff,
    required_paired_sample_size,
    spearman_correlation,
)

_TASK_AGG_SQL = """
WITH task_rollup AS (
    SELECT
        strategy,
        task_id,
        SUM(cost_usd) AS task_cost,
        SUM(latency_ms) AS task_latency,
        COUNT(*) AS n_attempts,
        SUM(CASE WHEN action = 'escalate' THEN 1 ELSE 0 END) AS n_escalations,
        SUM(
            CASE
                WHEN final_status IS NULL AND action IN ('escalate', 'retry', 'best_of_n')
                THEN cost_usd ELSE 0.0
            END
        ) AS wasted_cost,
        MAX(
            CASE WHEN final_status IS NOT NULL THEN COALESCE(oracle_correct, 0) ELSE 0 END
        ) AS correct,
        MAX(CASE WHEN final_status IS NOT NULL THEN level_id ELSE '' END) AS final_level,
        MAX(CASE WHEN step = 0 THEN verifier_passed ELSE 0 END) AS step0_passed,
        MAX(CASE WHEN final_status IS NOT NULL THEN verifier_passed ELSE 0 END) AS final_ver_passed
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
    final_level,
    step0_passed,
    final_ver_passed
FROM task_rollup
ORDER BY strategy, task_id;
"""

_CONFIDENCE_SQL = """
SELECT verbalized_confidence, COALESCE(oracle_correct, verifier_passed)
FROM attempts
WHERE verbalized_confidence IS NOT NULL
  AND (oracle_correct IS NOT NULL OR final_status IS NOT NULL);
"""

_DIFF_RANK = {
    "easy": 1,
    "simple": 1,
    "medium": 2,
    "moderate": 2,
    "hard": 3,
    "challenging": 3,
    "extra": 4,
}


def _fmt_ci(est: float, lo: float, hi: float, *, scale: float = 1.0, decimals: int = 1) -> str:
    return f"{est * scale:.{decimals}f} [{lo * scale:.{decimals}f}, {hi * scale:.{decimals}f}]"


class TaskRow(NamedTuple):
    task_id: str
    cost: float
    latency: float
    n_attempts: int
    n_escalations: int
    wasted: float
    correct: int
    final_level: str
    step0_passed: int
    final_ver_passed: int


def _build_hypotheses_section(
    by_strat: dict[str, list[TaskRow]],
    conf_rows: list[tuple[float, int]],
    tasks_by_id: dict[str, Task] | None,
    *,
    n_resamples: int,
    seed: int,
    margin: float = 0.02,
    cost_target: float = 0.40,
) -> str | None:
    by_map: dict[str, dict[str, TaskRow]] = {
        s: {r.task_id: r for r in rows} for s, rows in by_strat.items()
    }
    verdict_rows: list[str] = []

    # H1 (primary, pre-registered): S4 vs S2
    if "S4" in by_map and "S2" in by_map:
        shared = sorted(set(by_map["S4"]) & set(by_map["S2"]))
        if shared:
            s4_acc = [by_map["S4"][t].correct for t in shared]
            s2_acc = [by_map["S2"][t].correct for t in shared]
            s4_cost = [by_map["S4"][t].cost for t in shared]
            s2_cost = [by_map["S2"][t].cost for t in shared]
            ni = non_inferiority_test(
                s4_acc, s2_acc, margin=margin, n_resamples=n_resamples, seed=seed
            )
            has_pos_cost = sum(s2_cost) > 0.0
            red = (
                paired_bootstrap_cost_reduction(
                    s4_cost, s2_cost, n_resamples=n_resamples, seed=seed
                )
                if has_pos_cost
                else None
            )
            if ni.non_inferior and red is not None and red.ci_low >= cost_target:
                h1_v = "Confirmed"
            elif ni.clearly_violated or (red is not None and red.ci_high < cost_target):
                h1_v = "Refuted"
            else:
                h1_v = "Inconclusive"
            red_str = (
                f"cost_red={red.estimate * 100:.1f}% "
                f"[{red.ci_low * 100:.1f}%, {red.ci_high * 100:.1f}%]"
                if red is not None
                else "cost_red=N/A"
            )
            disc_count = sum(1 for a, b in zip(s4_acc, s2_acc, strict=True) if a != b)
            disc_rate = disc_count / len(shared)
            n_req = required_paired_sample_size(disc_rate, margin=margin)
            be_note = ""
            if "S1" in by_map:
                s1_mean = sum(r.cost for r in by_map["S1"].values()) / max(1, len(by_map["S1"]))
                s2_mean = sum(s2_cost) / max(1, len(s2_cost))
                be_note = f", break_even_p0={break_even_l0_pass_rate(s1_mean, s2_mean) * 100:.1f}%"
            verdict_rows.append(
                f"| H1 (S4 vs S2) | `d={ni.diff * 100:+.1f} pp` "
                f"(95% lower `{ni.ci_low_one_sided * 100:+.1f} pp`), {red_str}, "
                f"`disc={disc_rate * 100:.1f}%` (`n_req={n_req}`){be_note} | **{h1_v}** |"
            )

    # Exploratory H2 (S4 vs S7) and H3 (S5b vs S3) with Holm-Bonferroni correction
    exp_raw_p: list[float] = []
    h2_data: tuple[float, float, float, bool, bool] | None = None
    if "S4" in by_map and "S7" in by_map:
        sh2 = sorted(set(by_map["S4"]) & set(by_map["S7"]))
        if sh2:
            s4_a = [by_map["S4"][t].correct for t in sh2]
            s7_a = [by_map["S7"][t].correct for t in sh2]
            s4_c = [by_map["S4"][t].cost for t in sh2]
            s7_c = [by_map["S7"][t].cost for t in sh2]
            ni2 = non_inferiority_test(
                s4_a, s7_a, margin=margin, n_resamples=n_resamples, seed=seed
            )
            cdiff = paired_bootstrap_diff(s4_c, s7_c, n_resamples=n_resamples, seed=seed)
            mc2 = mcnemar_exact(s4_a, s7_a)
            exp_raw_p.append(mc2.pvalue)
            s4_dom = ni2.non_inferior and cdiff.ci_high < 0.0
            s7_dom = ni2.clearly_violated and cdiff.ci_low > 0.0
            h2_data = (ni2.diff, cdiff.estimate, cdiff.ci_high, s4_dom, s7_dom)

    h3_data: tuple[float, float, float] | None = None
    if "S5b" in by_map and "S3" in by_map:
        sh3 = sorted(set(by_map["S5b"]) & set(by_map["S3"]))
        if sh3:
            s5b_a = [by_map["S5b"][t].correct for t in sh3]
            s3_a = [by_map["S3"][t].correct for t in sh3]
            adiff = paired_bootstrap_diff(s5b_a, s3_a, n_resamples=n_resamples, seed=seed)
            mc3 = mcnemar_exact(s5b_a, s3_a)
            exp_raw_p.append(mc3.pvalue)
            h3_data = (adiff.estimate, adiff.ci_low, adiff.ci_high)

    holm_p = holm_correction(exp_raw_p)
    p_idx = 0
    if h2_data is not None:
        diff2, cest, chi, s4_dom, s7_dom = h2_data
        adj_p2 = holm_p[p_idx]
        p_idx += 1
        v2 = "Confirmed" if s4_dom else ("Refuted" if s7_dom else "Inconclusive")
        verdict_rows.append(
            f"| H2 (S4 vs S7, exploratory) | `acc_diff={diff2 * 100:+.1f} pp`, "
            f"`cost_diff=${cest:+.6f}` (CI_high `${chi:+.6f}`), Holm `p={adj_p2:.3f}` | **{v2}** |"
        )
    if h3_data is not None:
        aest, alo, ahi = h3_data
        adj_p3 = holm_p[p_idx]
        v3 = "Refuted" if (alo > 0.0 and adj_p3 < 0.05) else "Confirmed"
        verdict_rows.append(
            f"| H3 (S5b vs S3, exploratory) | `acc_diff={aest * 100:+.1f} pp` "
            f"[{alo * 100:+.1f}, {ahi * 100:+.1f}], Holm `p={adj_p3:.3f}` | **{v3}** |"
        )

    # H4: Verbalized confidence AUROC for error prediction
    if conf_rows:
        y_err = [1 if int(ok) == 0 else 0 for _c, ok in conf_rows]
        err_scores = [1.0 - float(c) for c, _ok in conf_rows]
        if 0 < sum(y_err) < len(y_err):
            auroc = compute_auroc(y_err, err_scores)
            v4 = "Confirmed" if auroc < 0.65 else ("Refuted" if auroc >= 0.75 else "Inconclusive")
            verdict_rows.append(
                f"| H4 (Confidence Error AUROC) | "
                f"`AUROC={auroc:.3f}` (n={len(conf_rows)}) | **{v4}** |"
            )

    # H5: Spearman correlation between difficulty rank and L0 pass rate
    l0_strat = "S1" if "S1" in by_map else None
    if l0_strat and tasks_by_id:
        ranks: list[int] = []
        passes: list[int] = []
        for tid, row in by_map[l0_strat].items():
            t = tasks_by_id.get(tid)
            if t is not None and t.difficulty.lower() in _DIFF_RANK:
                ranks.append(_DIFF_RANK[t.difficulty.lower()])
                passes.append(row.correct)
        if len(set(ranks)) >= 2 and len(set(passes)) >= 2:
            sp = spearman_correlation(ranks, passes)
            v5 = "Confirmed" if (sp.rho < 0.0 and sp.pvalue < 0.05) else "Refuted"
            verdict_rows.append(
                f"| H5 (Difficulty vs L0 Pass) | "
                f"`rho={sp.rho:+.3f}`, `p={sp.pvalue:.4f}` | **{v5}** |"
            )

    if not verdict_rows:
        return None
    return "\n".join(
        [
            "\n## Hypothesis Verdicts (H1–H5)\n",
            "| Hypothesis | Evidence | Verdict |",
            "|---|---|---|",
            *verdict_rows,
        ]
    )


def generate_report(
    run_dir: Path,
    *,
    tasks_by_id: dict[str, Task] | None = None,
    n_resamples: int = 10000,
    seed: int = 1234,
) -> str:
    """Generate metrics with CIs, funnel, extended stats, H1-H5 verdicts, and Pareto plot."""
    db_path = run_dir / "traces.db"
    if not db_path.exists():
        raise FileNotFoundError(f"Trace database not found at {db_path}")

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(_TASK_AGG_SQL).fetchall()
        raw_conf = conn.execute(_CONFIDENCE_SQL).fetchall()
    finally:
        conn.close()

    if not rows:
        raise ValueError(f"No trace rows found in {db_path}")

    by_strat: dict[str, list[TaskRow]] = defaultdict(list)
    for strat, tid, cost, lat, n_att, n_esc, wasted, corr, flvl, s0_ok, f_vpass in rows:
        by_strat[str(strat)].append(
            TaskRow(
                task_id=str(tid),
                cost=float(cost),
                latency=float(lat),
                n_attempts=int(n_att),
                n_escalations=int(n_esc),
                wasted=float(wasted),
                correct=int(corr),
                final_level=str(flvl),
                step0_passed=int(s0_ok),
                final_ver_passed=int(f_vpass),
            )
        )
    conf_rows = [(float(r[0]), int(r[1])) for r in raw_conf]
    s1_correct_by_tid = {r.task_id: r.correct for r in by_strat["S1"]} if "S1" in by_strat else {}

    sections: list[str] = []

    # 1. Main metrics table with 95% CIs
    lines = [
        "## Strategy Metrics (95% Bootstrap CI)\n",
        "| Strategy | Tasks | Accuracy (%) | Mean Cost ($) | Wasted Spend ($) | "
        "p95 Latency (ms) | Escalation Rate (%) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    ext_lines = [
        "\n## Extended Latency, Tail Cost & Escalation Precision/Recall\n",
        "| Strategy | p95 Cost ($) | p50 Latency (ms) | p99 Latency (ms) | "
        "Esc. Precision (%) | Esc. Recall (%) | False-Pass (%) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    pareto_pts: list[tuple[str, float, float]] = []
    for strat in sorted(by_strat):
        items = by_strat[strat]
        accs = [it.correct for it in items]
        costs = [it.cost for it in items]
        wasted = [it.wasted for it in items]
        lats = [it.latency for it in items]
        escs = [1 if it.n_escalations > 0 else 0 for it in items]

        acc_ci = bootstrap_ci(accs, stat="mean", n_resamples=n_resamples, seed=seed)
        cost_ci = bootstrap_ci(costs, stat="mean", n_resamples=n_resamples, seed=seed)
        p95_cost = bootstrap_ci(costs, stat="p95", n_resamples=n_resamples, seed=seed)
        waste_ci = bootstrap_ci(wasted, stat="mean", n_resamples=n_resamples, seed=seed)
        p50_lat = bootstrap_ci(lats, stat="p50", n_resamples=n_resamples, seed=seed)
        lat_ci = bootstrap_ci(lats, stat="p95", n_resamples=n_resamples, seed=seed)
        p99_lat = bootstrap_ci(lats, stat="p99", n_resamples=n_resamples, seed=seed)
        esc_ci = bootstrap_ci(escs, stat="mean", n_resamples=n_resamples, seed=seed)

        # Escalation precision & recall vs L0 oracle correctness (S1 if present, else step0_passed)
        tp = fp = fn = 0
        for it in items:
            escalated = it.n_escalations > 0
            l0_wrong = (
                (s1_correct_by_tid[it.task_id] == 0)
                if it.task_id in s1_correct_by_tid
                else (it.step0_passed == 0)
            )
            if escalated and l0_wrong:
                tp += 1
            elif escalated and not l0_wrong:
                fp += 1
            elif not escalated and l0_wrong:
                fn += 1
        prec_str = f"{100.0 * tp / (tp + fp):.1f}%" if (tp + fp) > 0 else "N/A"
        rec_str = f"{100.0 * tp / (tp + fn):.1f}%" if (tp + fn) > 0 else "N/A"
        v_passes = sum(1 for it in items if it.final_ver_passed == 1)
        v_false_passes = sum(1 for it in items if it.final_ver_passed == 1 and it.correct == 0)
        fp_rate_str = f"{100.0 * v_false_passes / v_passes:.1f}%" if v_passes > 0 else "N/A"

        pareto_pts.append((strat, cost_ci.estimate, acc_ci.estimate * 100.0))
        lines.append(
            f"| {strat} | {len(items)} | "
            f"{_fmt_ci(acc_ci.estimate, acc_ci.ci_low, acc_ci.ci_high, scale=100.0, decimals=1)} | "
            f"{_fmt_ci(cost_ci.estimate, cost_ci.ci_low, cost_ci.ci_high, decimals=6)} | "
            f"{_fmt_ci(waste_ci.estimate, waste_ci.ci_low, waste_ci.ci_high, decimals=6)} | "
            f"{_fmt_ci(lat_ci.estimate, lat_ci.ci_low, lat_ci.ci_high, decimals=1)} | "
            f"{_fmt_ci(esc_ci.estimate, esc_ci.ci_low, esc_ci.ci_high, scale=100.0, decimals=1)} |"
        )
        ext_lines.append(
            f"| {strat} | {p95_cost.estimate:.6f} | {p50_lat.estimate:.1f} | "
            f"{p99_lat.estimate:.1f} | {prec_str} | {rec_str} | {fp_rate_str} |"
        )
    sections.append("\n".join(lines))
    sections.append("\n".join(ext_lines))

    # 2. Escalation funnel (final level distribution)
    all_levels = sorted(
        {it.final_level for items in by_strat.values() for it in items if it.final_level}
    )
    if all_levels:
        f_lines = [
            "\n## Escalation Funnel (Final Level Share)\n",
            "| Strategy | " + " | ".join(all_levels) + " |",
            "|---|" + "|".join("---:" for _ in all_levels) + "|",
        ]
        for strat in sorted(by_strat):
            items = by_strat[strat]
            n = len(items)
            counts = {lvl: sum(1 for it in items if it.final_level == lvl) for lvl in all_levels}
            cells = [f"{counts[lvl]} ({100.0 * counts[lvl] / n:.1f}%)" for lvl in all_levels]
            f_lines.append(f"| {strat} | " + " | ".join(cells) + " |")
        sections.append("\n".join(f_lines))

    # 3. Per-difficulty & Public vs Custom Held-Out breakdown
    if tasks_by_id:
        d_lines = [
            "\n## Per-Difficulty Breakdown\n",
            "| Strategy | Difficulty | Tasks | Accuracy (%) | Mean Cost ($) |",
            "|---|---|---:|---:|---:|",
        ]
        for strat in sorted(by_strat):
            by_diff: dict[str, list[tuple[int, float]]] = defaultdict(list)
            for it in by_strat[strat]:
                task = tasks_by_id.get(it.task_id)
                diff = task.difficulty if task is not None else "unknown"
                by_diff[diff].append((it.correct, it.cost))
            for diff in sorted(by_diff):
                d_items = by_diff[diff]
                d_acc = 100.0 * sum(x[0] for x in d_items) / len(d_items)
                d_cost = sum(x[1] for x in d_items) / len(d_items)
                d_lines.append(
                    f"| {strat} | {diff} | {len(d_items)} | {d_acc:.1f}% | {d_cost:.6f} |"
                )
        sections.append("\n".join(d_lines))

        groups_present = {
            ("custom_heldout" if "custom" in t.dataset.lower() else "public")
            for t in tasks_by_id.values()
        }
        if len(groups_present) >= 2:
            g_lines = [
                "\n## Public vs. Custom Held-Out Comparison\n",
                "| Strategy | Subset | Tasks | Accuracy (%) | Mean Cost ($) |",
                "|---|---|---:|---:|---:|",
            ]
            for strat in sorted(by_strat):
                by_grp: dict[str, list[tuple[int, float]]] = defaultdict(list)
                for it in by_strat[strat]:
                    task = tasks_by_id.get(it.task_id)
                    grp = (
                        "custom_heldout"
                        if (task is not None and "custom" in task.dataset.lower())
                        else "public"
                    )
                    by_grp[grp].append((it.correct, it.cost))
                for grp in sorted(by_grp):
                    g_items = by_grp[grp]
                    g_acc = 100.0 * sum(x[0] for x in g_items) / len(g_items)
                    g_cost = sum(x[1] for x in g_items) / len(g_items)
                    g_lines.append(
                        f"| {strat} | {grp} | {len(g_items)} | {g_acc:.1f}% | {g_cost:.6f} |"
                    )
            sections.append("\n".join(g_lines))

    # 4. Hypothesis verdicts (H1-H5)
    hyp_section = _build_hypotheses_section(
        by_strat, conf_rows, tasks_by_id, n_resamples=n_resamples, seed=seed
    )
    if hyp_section is not None:
        sections.append(hyp_section)

    # 5. Pareto plot (Mean Cost vs Accuracy)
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
