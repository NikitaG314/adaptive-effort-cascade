# Progress

## M0. Scaffolding

Acceptance commands:
- `uv run pytest -q`: `4 passed in 1.19s`
- `uv run mypy src`: `Success: no issues found in 4 source files`
- `uv run ruff check .`: `All checks passed!`
- `uv run aec --help`: lists `run`, `estimate`, `report`, `freeze`, `prepare-data`.

## M1. Foundation: execution, verification, cost, trace

### Implemented Components
- **Cost Accounting (`src/aec/cost.py`)**: Computes USD cost from provider-reported `Usage` (`tokens_in`, `tokens_out`, `tokens_thinking`, `cache_read`, `cache_write`) and `LevelConfig` pricing. Supports `thinking_billed_separately` flag to prevent double-counting when providers include reasoning tokens in `output_tokens` (verified via `ctx7` against `anthropic-sdk-python` and `openai-python`). Refuses to run if any price or `price_as_of` is `TODO_VERIFY`.
- **Deterministic Response Cache (`src/aec/cache.py`)**: SQLite-backed store keyed by `sha256(task_id | level_id | prompt_hash | attempt_index | seed | request_params_hash)`. Warm-cache re-runs return the cached `Attempt` with zero API calls.
- **Budget Controller (`src/aec/budget.py`)**: `StrictBudgetController` enforces `max_total_usd`, `max_usd_per_task`, `max_escalations`, `max_attempts_per_task`, and `max_wall_seconds_per_task` before every `Executor` call, rejecting `TODO_SET` placeholders.
- **Trace Logger (`src/aec/trace.py`)**: `TraceLogger` appends each attempt as JSON to `results/<run_id>/traces.jsonl` and mirrors it into `results/<run_id>/traces.db` (`attempts` table) matching `ARCHITECTURE.md` section 8.
- **SQL Oracle Verifier (`src/aec/verifier/sql_oracle.py`)**: Executes model SQL and `gold_sql` in a read-only SQLite sandbox (`mode=ro`, `uri=True`) with `set_progress_handler` timeout, `row_cap`, and strict single-statement `SELECT`/`WITH` validation (rejecting DML/DDL and multi-statement SQL). Compares results as multisets unless `gold_sql` has a top-level `ORDER BY`.
- **Executors & Factory (`src/aec/executor/`)**:
  - `MockExecutor` (`mock.py`): scriptable offline outputs, usage, latency, and errors.
  - `AnthropicExecutor` (`anthropic.py`) & `OpenAIExecutor` (`openai.py`): lazy-initialized official async SDKs (`AsyncAnthropic`, `AsyncOpenAI` with `OPENAI_BASE_URL` support), shared `call_with_retry` (`retry.py`) with semaphore concurrency limit and exponential backoff on 429/5xx, `TODO_VERIFY` guard on `request_params`, and fixture-tested usage parsers.
  - `create_executor` (`factory.py`): resolves `"anthropic"`, `"openai"`, `"openai_compatible"`, and `"mock"`.
- **Dataset Loaders (`src/aec/data/`)**: `prepare_spider` and `prepare_bird` normalize raw Spider/BIRD files into `Task` JSONL; `aec prepare-data` invokes them or points to `src/aec/data/README.md` (no datasets committed).

### Acceptance & Verification
- `uv run ruff check .`: `All checks passed!`
- `uv run mypy src`: `Success: no issues found in 20 source files`
- `uv run pytest -q`: `11 passed in 4.82s` (includes S1 & S2 over 20 dev tasks with `MockExecutor` and SQLite traces written, and hand-computed cost assertions `$0.0028` and `$0.0320`).

## M2. Cascade

### Implemented Components
- **Fixed Router (`src/aec/router/base.py`, `src/aec/router/fixed.py`)**: Defines the `Router` protocol and `FixedRouter(level_id)` returning a constant start level (`L0` for cascades and S1, `L3` for S2).
- **Cascade & Fixed Policies (`src/aec/policy/base.py`, `src/aec/policy/cascade.py`)**:
  - `FixedPolicy` (P0/P1): stops after one attempt without escalating, while still classifying missing-schema/missing-DB failures as `blocked`.
  - `CascadePolicy` (P2/P2b): traverses any configured `ladder` (e.g. `[L0, L1, L2, L3]` for P2 or `[L0, L2, L3]` for P2b), passing structured verifier error feedback (`format_feedback`) into `Context.feedback_block` while keeping `SYSTEM_PROMPT` byte-identical across attempts to preserve provider prompt caching.
  - Stop rules enforced: `blocked` (missing schema or missing SQLite DB file — zero escalations), `max_escalations` cap, and `top_level_failed` at the end of the ladder.
- **Core Solve Loop & Harness (`src/aec/harness.py`)**:
  - `solve_task`: executes `Router -> BudgetController.authorize -> ResponseCache / Executor.run -> Verifier.check -> TraceLogger.log -> EscalationPolicy.next`. Every attempt is persisted to JSONL and SQLite before the next step starts. If `BudgetController.authorize` denies mid-cascade, `TraceLogger.mark_task_final` updates the final logged attempt to `final_status="budget_exceeded"` in both SQLite and JSONL so task-level SQL rollups stay exact.
  - `run_strategy_split`: runs tasks under bounded `asyncio.Semaphore(concurrency)`, skips `(run_id, task_id, strategy)` entries already finalized in `traces.db` for crash-resumability, shares `ResponseCache` across strategies (so `S4` reuses `S1`'s `L0` calls with zero duplicate calls), and writes `results/<run_id>/manifest.json` (`run_id`, `split`, `strategies`, `config_hash`, `split_hash`, `git_commit`, `price_as_of`).
  - `check_frozen_test_guard`: enforces `AGENTS.md` rule 8 (`--split test` requires `--final` AND matching `config_hash` in `data/splits.json`).
- **SQL Summary Report & CLI (`src/aec/report.py`, `src/aec/cli.py`)**:
  - `generate_summary_table` aggregates task-level accuracy, mean/total USD cost, mean latency, and escalation rate directly from SQLite `attempts` and writes `results/<run_id>/summary.md`.
  - `aec run` and `aec report` wired in `cli.py`, refusing unverified `TODO_VERIFY` provider configs per `AGENTS.md` rule 3.

### Acceptance & Verification
- `uv run ruff check .`: `All checks passed!`
- `uv run ruff format --check src tests`: `32 files already formatted`
- `uv run mypy src`: `Success: no issues found in 28 source files`
- `uv run pytest -v`: `15 passed in 7.99s` (verifies L0 pass, L2 pass after two failures, P2b skip-level top fail, mid-cascade budget denial, `max_escalations` stop, `blocked` stop, frozen test guard, 50-task S1/S2/S4 shared-cache run, resumability, and `aec report` Markdown table).
- *Deviation note*: Real-executor 50-task run is deferred until `configs/levels.yaml` (`TODO_VERIFY`), `configs/experiments.yaml` (`TODO_SET`), API credentials, and raw Spider/BIRD datasets are supplied by the user.


