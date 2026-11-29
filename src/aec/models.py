from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class LevelConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    provider: str
    model: str
    base_url: str | None = None
    api_key_env: str | None = None
    request_params: dict[str, Any]
    max_output_tokens: int
    temperature: float | None = None
    price_in_per_mtok: float | Literal["TODO_VERIFY"]
    price_out_per_mtok: float | Literal["TODO_VERIFY"]
    price_cache_read_per_mtok: float | Literal["TODO_VERIFY"]
    price_cache_write_per_mtok: float | Literal["TODO_VERIFY"]
    price_as_of: date | Literal["TODO_VERIFY"]


class Task(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    dataset: str
    difficulty: str
    question: str
    db_id: str
    schema_text: str
    gold_sql: str | None = None


class Usage(BaseModel):
    model_config = ConfigDict(frozen=True)

    tokens_in: int
    tokens_out: int
    tokens_thinking: int = 0
    cache_read: int = 0
    cache_write: int = 0


class Attempt(BaseModel):
    model_config = ConfigDict(frozen=True)

    step: int
    level_id: str
    output: str
    usage: Usage
    cost_usd: float
    latency_ms: int
    verbalized_confidence: float | None = None
    escalate_tool_called: bool = False
    escalate_reason: str | None = None
    escalate_required_level: str | None = None


class VerifierResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    passed: bool
    signal: Literal[
        "ok",
        "exec_error",
        "parse_error",
        "mismatch",
        "empty",
        "inconsistent",
        "timeout",
    ]
    detail: str


class State(BaseModel):
    model_config = ConfigDict(frozen=True)

    task: Task
    level_id: str
    attempts: list[Attempt]
    verifier_results: list[VerifierResult]
    spent_usd: float
    elapsed_s: float
    escalations: int


class Action(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["escalate", "retry", "best_of_n", "stop"]
    level_id: str | None = None
    n: int | None = None
    feedback: str | None = None
    reason: str


class TaskResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    task_id: str
    strategy: str
    final_status: Literal["passed", "failed", "blocked", "budget_exceeded"]
    final_output: str | None = None
    oracle_correct: bool | None = None
    total_cost_usd: float
    total_latency_ms: int
    n_attempts: int
    escalations: int
    final_level_id: str


class PlannedCall(BaseModel):
    model_config = ConfigDict(frozen=True)

    level_id: str
    estimated_input_tokens: int
    max_output_tokens: int
    max_cost_usd: float


class Context(BaseModel):
    model_config = ConfigDict(frozen=True)

    system_prompt: str
    task_prompt: str
    feedback_block: str | None = None
    enable_escalate_tool: bool = False
