from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from aec.cli import app
from aec.config import (
    load_experiment_config,
    load_levels_config,
    load_policies_config,
)
from aec.models import Task, Usage


def test_models_frozen() -> None:
    usage = Usage(tokens_in=10, tokens_out=5)
    with pytest.raises(ValidationError):
        usage.tokens_in = 20  # type: ignore[misc]

    task = Task(
        id="t1",
        dataset="spider",
        difficulty="easy",
        question="Count users",
        db_id="app",
        schema_text="CREATE TABLE users(id INT);",
    )
    assert task.gold_sql is None


def test_load_repo_configs() -> None:
    root = Path(__file__).resolve().parent.parent
    levels = load_levels_config(root / "configs" / "levels.yaml")
    assert levels.ladder == ["L0", "L1", "L2", "L3"]
    assert len(levels.levels) == 4

    policies = load_policies_config(root / "configs" / "policies.yaml")
    assert "P0" in policies.policies
    assert "P2" in policies.policies

    exp = load_experiment_config(root / "configs" / "experiments.yaml")
    assert exp.experiment.name == "sql-cascade-v1"
    assert exp.experiment.budget.max_escalations == 3


def test_experiment_missing_budget_fails(tmp_path: Path) -> None:
    bad_yaml = tmp_path / "bad_exp.yaml"
    bad_yaml.write_text(
        """
experiment:
  name: test
  seed: 1
  datasets: [spider_dev]
  splits_file: data/splits.json
  concurrency: 1
  strategies:
    S1: { router: fixed, level: L0, policy: P0, verifier: none }
  stats: { bootstrap_resamples: 100, noninferiority_margin_pp: 2.0, cost_reduction_target: 0.40 }
""",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_experiment_config(bad_yaml)


def test_cli_help_lists_five_commands() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for cmd in ("run", "estimate", "report", "freeze", "prepare-data"):
        assert cmd in result.output
