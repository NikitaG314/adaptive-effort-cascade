"""Standalone script: generate a Cost vs. Accuracy Pareto plot from a traces.jsonl file."""

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from estimate_cost import summarize_traces


def plot_pareto(jsonl_path: Path, out_path: Path) -> None:
    rows = summarize_traces(jsonl_path)
    if not rows:
        raise ValueError(f"No trace records found in {jsonl_path}")

    fig, ax = plt.subplots(figsize=(7, 4.5))
    xs = [float(r["mean_cost_usd"]) for r in rows]
    ys = [float(r["accuracy"]) * 100.0 for r in rows]
    ax.scatter(xs, ys, zorder=3)
    frontier: list[tuple[float, float]] = []
    for x, y in sorted(zip(xs, ys, strict=True), key=lambda p: (p[0], -p[1])):
        if not frontier or y > frontier[-1][1]:
            frontier.append((x, y))
    if len(frontier) > 1:
        ax.plot([p[0] for p in frontier], [p[1] for p in frontier], "--", alpha=0.6, zorder=2)
    for r, x, y in zip(rows, xs, ys, strict=True):
        ax.annotate(
            str(r["strategy"]), (x, y), textcoords="offset points", xytext=(5, 4), fontsize=9
        )
    ax.set_xlabel("Mean Cost per Task (USD)")
    ax.set_ylabel("Accuracy (%)")
    ax.set_title("Cost vs. Accuracy (Pareto)")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Plot Cost vs. Accuracy Pareto from traces.jsonl.")
    parser.add_argument("traces_jsonl", type=Path, help="Path to traces.jsonl")
    parser.add_argument("--out", type=Path, default=Path("pareto.png"), help="Output PNG path")
    args = parser.parse_args()
    plot_pareto(args.traces_jsonl, args.out)
    print(f"Saved Pareto plot to {args.out}")


if __name__ == "__main__":
    main()
