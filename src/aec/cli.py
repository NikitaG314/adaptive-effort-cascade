import typer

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
def prepare_data() -> None:
    """Prepare Spider/BIRD datasets and splits."""
    raise typer.Exit(code=0)


if __name__ == "__main__":
    app()
