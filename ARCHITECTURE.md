# ARCHITECTURE: Adaptive Effort Cascade (`aec`)

`aec` evaluates whether an objective-verifier-controlled LLM escalation ladder matches always-strongest quality at lower cost on text-to-SQL. See [PRD.md](PRD.md) for goals and hypotheses, [EVAL_PLAN.md](EVAL_PLAN.md) for strategy definitions (`S1`–`S8`, `S5b`) and statistical tests, and [docs/DESIGN.md](docs/DESIGN.md) for design rationale, alternatives considered, and security/operational risks.

## 1. Flow

```
Task
 -> Router.route(task) -> start level
 -> loop:
      BudgetController.authorize(state, planned_call)  -- deny -> finalize(budget_exceeded)
      Executor.run(task, level, context) -> Attempt
      Verifier.check(task, attempt.output) -> VerifierResult
      TraceLogger.log(attempt, verifier_result, state)
      passed -> finalize(passed)
      failed -> EscalationPolicy.next(state) -> Action
           ESCALATE(level) | RETRY(feedback) | BEST_OF_N(n) | STOP(reason)
```

Strategies S1-S8 are combinations of (Router, Policy, Verifier mode). The Executor is never changed per strategy.

## 2. Data models (`models.py`, pydantic v2)

```python
class LevelConfig(BaseModel):
    id: str                      # "L0".."L3"
    provider: str                # e.g. "anthropic", "openai", "google", "openai_compatible"
    model: str
    request_params: dict[str, Any]   # opaque passthrough (effort/thinking etc.), verified against provider docs
    max_output_tokens: int
    temperature: float | None
    price_in_per_mtok: float
    price_out_per_mtok: float    # thinking tokens billed as output
    price_cache_read_per_mtok: float
    price_cache_write_per_mtok: float
    price_as_of: date

class Task(BaseModel):
    id: str
    dataset: str                 # "spider" | "bird" | "custom"
    difficulty: str              # "easy"|"medium"|"hard"|"extra"|"unknown"
    question: str
    db_id: str
    schema_text: str
    gold_sql: str | None         # NEVER read by deployable verifier or executor

class Usage(BaseModel):
    tokens_in: int; tokens_out: int; tokens_thinking: int
    cache_read: int; cache_write: int

class Attempt(BaseModel):
    step: int; level_id: str; output: str; usage: Usage
    cost_usd: float; latency_ms: int
    verbalized_confidence: float | None
    escalate_tool_called: bool; escalate_reason: str | None

class VerifierResult(BaseModel):
    passed: bool
    signal: Literal["ok","exec_error","parse_error","mismatch","empty","inconsistent","timeout"]
    detail: str                  # safe to feed back to the model

class State(BaseModel):
    task: Task; level_id: str; attempts: list[Attempt]
    verifier_results: list[VerifierResult]
    spent_usd: float; elapsed_s: float; escalations: int

class Action(BaseModel):
    kind: Literal["escalate","retry","best_of_n","stop"]
    level_id: str | None; n: int | None; feedback: str | None; reason: str

class TaskResult(BaseModel):
    task_id: str; strategy: str; final_status: Literal["passed","failed","blocked","budget_exceeded"]
    final_output: str | None; oracle_correct: bool | None
    total_cost_usd: float; total_latency_ms: int; n_attempts: int; escalations: int
    final_level_id: str
```

## 3. Interfaces

```python
class Executor(Protocol):
    async def run(self, task: Task, level: LevelConfig, context: Context, *, step: int = 0) -> Attempt: ...
    def estimate(self, task: Task, level: LevelConfig, context: Context) -> PlannedCall: ...

class Verifier(Protocol):
    def check(self, task: Task, output: str) -> VerifierResult: ...

class Router(Protocol):
    def route(self, task: Task) -> str: ...        # returns level id

class EscalationPolicy(Protocol):
    def next(self, state: State) -> Action: ...

class BudgetController(Protocol):
    def authorize(self, state: State, planned: PlannedCall) -> bool: ...
    def record(self, cost_usd: float) -> None: ...
```

`Context` carries: system prompt (stable across attempts of the same model to keep prompt caching effective), task prompt, and optional feedback block (previous output plus `VerifierResult.detail`).

## 4. Levels

Four levels in `configs/levels.yaml`: L0 (small model, minimal effort), L1 (small model, raised effort), L2 (mid model, medium effort), L3 (strongest model, high effort). Model ids and effort parameters are config only. Ladder order is the order in the file.

## 5. Policies

| ID | Behavior |
|---|---|
| P0 Fixed | Single level, one attempt, no escalation |
| P1 StaticRoute | `StaticRouter` picks the level once; no escalation |
| P2 Cascade | On verifier fail: next level up. Stop when passed, at top level, or budget/limit hit |
| P2b Cascade-skip | Ladder L0 -> L2 -> L3 (config `ladder: [L0, L2, L3]`) |
| P3 SelfEscalate | P2 plus an `escalate(reason, required_level)` tool exposed to the model; with a verifier (`S5`), tool calls are logged alongside verifier signals |
| P3b SelfEscalate (no verifier) | Variant (`S5b`) where `escalate(reason, required_level)` tool call is the sole escalation trigger (for `H3`) |
| P4 CascadeScaffold | Between levels: first `retry` with verifier feedback at the same level, then `best_of_n` (n from config), then escalate |

Stop rules: budget denied; `max_escalations` reached; top level failed (`failed`); failure classified as missing data/tool (`blocked`, no escalation).

Context on escalation: task, previous attempt output, verifier `detail`. Keep the system prompt byte-identical across attempts on the same model.

## 6. Verifiers

`SqlOracleVerifier(task.gold_sql)`: run model SQL and gold SQL in the read-only sandbox, compare result sets (order-insensitive unless gold has ORDER BY at top level). Used for scoring and for the oracle cascade (upper bound).

`SqlDeployableVerifier`: no gold. Checks: single SELECT/WITH; parses; executes within timeout; non-empty result if configured; optional self-consistency: K extra samples at the same level, pass if execution results agree at or above `agreement_threshold`. Self-consistency calls are billed and traced like any attempt.

Accuracy in every report is always measured by the oracle, regardless of which verifier drove the cascade. Report the gap between S4 (oracle-driven) and S8 (deployable-driven).

## 7. Budget controller

Limits (all required): `max_usd_per_task`, `max_total_usd` (per run), `max_escalations`, `max_wall_seconds_per_task`, `max_attempts_per_task`. `authorize` compares `state.spent_usd + planned.max_cost_usd` against limits, where `max_cost_usd` is computed from input token count plus `max_output_tokens` at level prices. Deny is final for that task.

## 8. Trace schema

One JSON object per attempt, appended to `results/<run_id>/traces.jsonl`, mirrored into SQLite table `attempts`:

| Field | Type |
|---|---|
| run_id, task_id, strategy, seed | str |
| step, level_id, model | int/str |
| request_params_hash | str |
| tokens_in, tokens_out, tokens_thinking, cache_read, cache_write | int |
| cost_usd | float |
| latency_ms | int |
| verifier_passed, verifier_signal, verifier_detail | bool/str |
| action, escalation_reason | str |
| verbalized_confidence | float or null |
| final_status | str (set on last attempt of the task) |
| oracle_correct | bool (set on last attempt) |
| cache_hit | bool |
| config_hash, git_commit, price_as_of | str |

Task-level aggregates are computed by SQL, never stored as the source of truth.

## 9. Cost accounting (`cost.py`)

```
cost = (tokens_in_uncached * p_in + cache_read * p_cache_read + cache_write * p_cache_write
        + (tokens_out + tokens_thinking_if_billed_separately) * p_out) / 1e6
```

Use the provider's reported usage fields. Where thinking tokens are already included in output tokens, do not double count; encode this per provider in the Executor and test it with fixtures. Cache hits from the local response cache have `cost_usd` equal to the originally recorded cost for reporting, flagged `cache_hit=true`, and consume zero real budget.

## 10. Response cache

Key: `sha256(task_id | level_id | prompt_hash | attempt_index | seed | request_params_hash)`. Stored value: full `Attempt`. Warm re-run must reproduce identical `TaskResult`s.

## 11. Harness

`run(strategy, split)`: iterate tasks with bounded concurrency, resume by skipping `(run_id, task_id, strategy)` already finalized. Strategies share cache entries where keys match (so S4 reuses S1's L0 calls where valid). The harness writes `results/<run_id>/manifest.json` (config hash, split hash, git commit, dates).

## 12. Router (`StaticRouter`)

v1: rule-based difficulty estimate (question length, number of tables in schema, presence of aggregation/join/nested keywords), mapped to a start level through thresholds tuned on dev only. A learned classifier is out of scope.
