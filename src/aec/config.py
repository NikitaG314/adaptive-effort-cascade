from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from aec.models import LevelConfig


class LevelsConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    ladder: list[str]
    levels: list[LevelConfig]


class BudgetConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_total_usd: float | Literal["TODO_SET"]
    max_usd_per_task: float | Literal["TODO_SET"]
    max_escalations: int
    max_attempts_per_task: int
    max_wall_seconds_per_task: float


class StrategyConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    router: str
    level: str | None = None
    policy: str
    verifier: str


class StatsConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    bootstrap_resamples: int
    noninferiority_margin_pp: float
    cost_reduction_target: float


class ExperimentBody(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    seed: int
    datasets: list[str]
    splits_file: str
    concurrency: int
    budget: BudgetConfig
    strategies: dict[str, StrategyConfig]
    stats: StatsConfig


class ExperimentConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    experiment: ExperimentBody


class PoliciesConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    policies: dict[str, dict[str, Any]]
    router: dict[str, Any]
    verifier: dict[str, Any]


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected mapping at root of {path}")
    return data


def load_levels_config(path: Path) -> LevelsConfig:
    return LevelsConfig.model_validate(_load_yaml(path))


def load_policies_config(path: Path) -> PoliciesConfig:
    return PoliciesConfig.model_validate(_load_yaml(path))


def load_experiment_config(path: Path) -> ExperimentConfig:
    return ExperimentConfig.model_validate(_load_yaml(path))
