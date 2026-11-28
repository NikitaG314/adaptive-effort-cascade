from pathlib import Path
from typing import Annotated

import typer

from aec.data.loaders import prepare_bird, prepare_spider

app = typer.Typer(
    name="aec",
    help="Adaptive Effort Cascade (aec) evaluation harness and CLI.",
    no_args_is_help=True,
)


@app.command()
def run(
    config: str = typer.Option(..., "--config", help="Path to experiments.yaml"),
    split: str = typer.Option("dev", "--split", help="Dataset split (dev or test)"),
    strategy: str = typer.Option(..., "--strategy", help="Strategy ID (e.g. S1..S8)"),
    final: bool = typer.Option(False, "--final", help="Required when running on frozen test split"),
) -> None:
    """Run a strategy over a dataset split."""
    raise typer.Exit(code=0)


@app.command()
def estimate(
    config: str = typer.Option(..., "--config", help="Path to experiments.yaml"),
) -> None:
    """Estimate cost per strategy without making API calls."""
    raise typer.Exit(code=0)


@app.command()
def report(
    run_id: str = typer.Option(..., "--run-id", help="Run ID to generate report for"),
) -> None:
    """Generate metrics tables and Pareto plot from traces."""
    raise typer.Exit(code=0)


@app.command()
def freeze(
    config: str = typer.Option(..., "--config", help="Path to experiments.yaml"),
) -> None:
    """Freeze test split and config hash into data/splits.json."""
    raise typer.Exit(code=0)


@app.command(name="prepare-data")
def prepare_data(
    raw_dir: Annotated[
        Path, typer.Option("--raw-dir", help="Raw datasets root")
    ] = Path("data/raw"),
    out_dir: Annotated[
        Path, typer.Option("--out-dir", help="Output JSONL dir")
    ] = Path("data/processed"),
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
