import sqlite3
from pathlib import Path

_TASK_AGG_SQL = """
WITH task_Rollup AS (
    SELECT
        strategy,
        task_id,
        SUM(cost_usd) AS task_cost,
        SUM(latency_ms) AS task_latency,
        COUNT(*) AS n_attempts,
        SUM(CASE WHEN action = 'escalate' THEN 1 ELSE 0 END) AS n_escalations,
        MAX(
            CASE WHEN final_status IS NOT NULL THEN COALESCE(oracle_correct, 0) ELSE 0 END
        ) AS correct
    FROM attempts
    GROUP BY strategy, task_id
)
SELECT
    strategy,
    COUNT(*) AS n_tasks,
    AVG(correct) AS accuracy,
    AVG(task_cost) AS mean_cost_usd,
    SUM(task_cost) AS total_cost_usd,
    AVG(task_latency) AS mean_latency_ms,
    AVG(CASE WHEN n_escalations > 0 THEN 1.0 ELSE 0.0 END) AS escalation_rate
FROM task_Rollup
GROUP BY strategy
ORDER BY strategy;
"""


def generate_summary_table(run_dir: Path) -> str:
    """Compute strategy metrics from SQLite attempts table and format as Markdown."""
    db_path = run_dir / "traces.db"
    if not db_path.exists():
        raise FileNotFoundError(f"Trace database not found at {db_path}")

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(_TASK_AGG_SQL).fetchall()
    finally:
        conn.close()

    header = (
        "| Strategy | Tasks | Accuracy | Mean Cost ($) | Total Cost ($) | "
        "Mean Latency (ms) | Escalation Rate |\n"
        "|---|---:|---:|---:|---:|---:|---:|"
    )
    lines = [header]
    for strategy, n_tasks, acc, mean_cost, total_cost, mean_lat, esc_rate in rows:
        lines.append(
            f"| {strategy} | {n_tasks} | {acc * 100:.1f}% | "
            f"{mean_cost:.6f} | {total_cost:.6f} | {mean_lat:.1f} | {esc_rate * 100:.1f}% |"
        )
    table = "\n".join(lines) + "\n"
    (run_dir / "summary.md").write_text(table, encoding="utf-8")
    return table
