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
- `uv run pytest -q`: `11 passed in 4.82s` (includes S1 & S2 over 20 dev tasks with `MockExecutor`, SQLite traces written, and hand-computed cost assertions `$0.0028` and `$0.0320`).

