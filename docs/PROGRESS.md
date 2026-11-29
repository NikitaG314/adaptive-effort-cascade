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

## M3. Remaining strategies and deployable verifier

### Implemented Components
- **Static Router & Threshold Tuning (`src/aec/router/static.py`)**:
  - `estimate_difficulty` and `StaticRouter` classify tasks (`easy` / `medium` / `hard` / `extra`) using schema table count, question length, and `hard_keywords`, mapping directly to start levels via `configs/policies.yaml`.
  - `tune_static_thresholds` provides a dev-only grid search over `(many_tables, long_question_chars)` to maximize separation between `easy` pass rate and harder failure rate.
- **Self-Escalation Policy (`src/aec/policy/selfescalate.py`)**:
  - `SelfEscalatePolicy` implements both `P3` (`S5`, `verifier_required=True`, logging `escalate_tool_called` as an auxiliary signal alongside verifier failure) and `P3b` (`S5b`, `verifier_required=False`, escalating *only* when the model invokes the self-escalation tool).
- **Scaffolding Policy (`src/aec/policy/scaffolding.py`) & `best_of_n` Solve Loop (`src/aec/harness.py`)**:
  - `CascadeScaffoldPolicy` (`P4` / `S6`) runs `retries_with_feedback` retries at the current level, then `best_of_n` samples at the same level, and only escalates after local scaffolding is exhausted.
  - `solve_task` executes `best_of_n` samples with per-sample `BudgetController.authorize`, `ResponseCache` keying, and `TraceLogger` recording, stopping immediately if any sample passes.
- **Deployable SQL Verifier (`src/aec/verifier/sql_deployable.py`)**:
  - Strictly isolated from `task.gold_sql` (verified via a sentinel `Task` subclass raising `AssertionError` if `gold_sql` is ever accessed).
  - Validates single `SELECT`/`WITH` syntax, read-only SQLite execution, `require_non_empty`, and `check_consistency` across `k` extra billed/traced samples in `solve_task` against `agreement_threshold`.
- **Verbalized Confidence Capture (`src/aec/harness.py`)**:
  - `extract_sql_and_confidence` parses optional JSON `{"sql", "confidence"}` or `CONFIDENCE: <float>` outputs into `Attempt.verbalized_confidence` and `TraceRecord.verbalized_confidence` for H4 AUROC analysis.
- **CLI Multi-Strategy Execution (`src/aec/cli.py`)**:
  - `aec run --strategy all` (or comma-separated strategies) executes `S1`–`S8` (including `S5b`) in one command with a shared `ResponseCache`.

### Acceptance & Verification
- `uv run ruff check .`: `All checks passed!`
- `uv run ruff format --check src tests`: `37 files already formatted`
- `uv run mypy src`: `Success: no issues found in 32 source files`
- `uv run pytest -v`: `19 passed` (verifies `StaticRouter` + tuning, `SqlDeployableVerifier` sentinel isolation + self-consistency, `S5b` tool-only escalation, `P4` retry + `best_of_n`, verbalized confidence extraction, and all strategies `S1`–`S8` on 50 dev tasks via a single `aec run --strategy all` command + `aec report`).

## M4. Statistics and report

### Implemented Components
- **Statistical Suite (`src/aec/stats.py`)**:
  - `bootstrap_ci` (percentile bootstrap with fixed seed), `mcnemar_exact`, `paired_bootstrap_diff`, `paired_bootstrap_cost_reduction` (SC2), `non_inferiority_test` (SC1 one-sided 95% CI), `holm_correction`, `spearman_correlation` (H5), and `compute_auroc` (H4 exact Mann-Whitney U with average midranks).
- **Report & Pareto Plot (`src/aec/report.py`)**:
  - `generate_report` reads `traces.db` (zero API calls) and writes `summary.md` and `pareto.png` (`matplotlib` `Agg` backend): strategy metrics table with 95% bootstrap CIs (accuracy, mean cost, wasted spend on escalated attempts, p95 latency, escalation rate), escalation funnel (final level share), and per-difficulty breakdown.
- **Cost Estimation & Split Freezing (`src/aec/cli.py`)**:
  - `aec estimate`: projects per-strategy mean and total USD cost without API calls, using observed mean tokens per level from dev `traces.db` when `--run-id` is supplied, or prompt/max-output upper bounds otherwise. Refuses `TODO_VERIFY` pricing.
  - `aec freeze`: writes stratified `dev`/`test` task IDs and `config_hash` into `splits_file`, enforced by `check_frozen_test_guard` on `--split test` (`--final` + matching `config_hash` required).

### Acceptance & Verification
- `uv run ruff check .`: `All checks passed!`
- `uv run ruff format --check src tests`: `40 files already formatted`
- `uv run mypy src`: `Success: no issues found in 33 source files`
- `uv run pytest -v`: `27 passed` (includes `test_m4_estimate_freeze_final_guard_and_zero_call_report` asserting `aec report` never constructs any executor).

## M5. Experiment, documentation, skill (Part 1 — High-Effort Deliverables Complete)

### Implemented Components
- **Custom Held-Out SQL Benchmark (`src/aec/data/custom_heldout.py`)**:
  - Deterministic builder (`build_heldout_db`, `prepare_custom_heldout`) wired into `aec prepare-data`, creating a brand-new 8-table logistics/fulfillment SQLite schema (`warehouses`, `suppliers`, `products`, `inventory`, `customers`, `orders`, `order_items`, `shipments`) with **108 hand-written SQL tasks** stratified evenly (`27 easy`, `27 medium`, `27 hard`, `27 extra`).
  - Verified by `tests/test_m5_heldout.py`: all 108 gold SQL queries execute cleanly in the read-only SQLite sandbox, return non-empty results, and pass both `SqlOracleVerifier` and `SqlDeployableVerifier`.
- **Project Documentation (`docs/DESIGN.md`, `docs/RESULTS.md`, `README.md`)**:
  - `docs/DESIGN.md`: Complete architecture specification covering Gates 1 & 2, the solve loop, module contracts, multi-provider factory, read-only SQLite sandbox security, oracle/deployable separation, frozen test-split guard, and statistical formulas.
  - `docs/RESULTS.md`: Publication-ready results document strictly honoring `PRD.md` SC5 (Honesty) — reports verified offline evidence today, marks live `S1`–`S8` tables and `H1`–`H5` verdicts as *Pending live run* (no fabricated numbers), documents failure analysis protocol, limitations, and exact reproduction commands.
  - `README.md`: Status and summary in the first 10 lines, offline quickstart, full CLI reference, and links to `DESIGN.md`, `RESULTS.md`, and `skill/SKILL.md`.
- **Skill Package — High-Effort Content (`skill/`)**:
  - Refined `skill/SKILL.md` with Gates 1 & 2, 8-step procedure, pitfalls, and reference links.
  - Authored `skill/references/signals.md`, `skill/references/policies.md`, `skill/references/verifiers.md`, `skill/references/eval-design.md`, and all 5 behavioral test scenarios in `skill/tests/scenarios.md`.

### Verification
- `uv run ruff check .`: `All checks passed!`
- `uv run ruff format --check src tests`: `42 files already formatted`
- `uv run mypy src`: `Success: no issues found in 34 source files`
- `uv run pytest -v`: `28 passed in 28.33s`
- *Skill package complete*: added standalone `skill/scripts/estimate_cost.py` and `skill/scripts/pareto_plot.py` plus reusable `skill/templates/` (`levels.yaml`, `trace_schema.json`, `policy_skeleton.py`), verified by `tests/test_m5_skill.py`. Remaining project work is strictly the live provider dev/test runs once `configs/levels.yaml`, `configs/experiments.yaml`, API keys, and Spider/BIRD datasets are supplied.

## Goldfish Review & Remediation (2026-11-28)

### Reviewed Scope
1. **Design Doc Review (`docs/DESIGN.md`, uninterrupted Stages 5–9)**:
   - Updated `docs/DESIGN.md` with strategy/level/hypothesis legend, explicit `Non-Goals`, `Operational Risks & Mitigations`, `Alternatives Considered`, `GeminiExecutor` (`thinking_billed_separately=True`), `cli.py`, `resolve_safe_db_path`, and `conn.set_authorizer`.
   - Moved `ResponseCache.get` before `BudgetController.authorize` in `src/aec/harness.py` so `$0` warm-cache replays are never blocked by tight budgets (`PRD.md` SC4), and updated `aec report` default `--bootstrap-resamples` to `10000`.
2. **Full-Project Interactive Review (`ARCHITECTURE.md` + `PRD.md`, `EVAL_PLAN.md`, `docs/RESULTS.md`, `configs/`, `src/aec/`, Stages 5–9)**:
   - Fixed `pending_best_of_n` reset in `src/aec/harness.py` so `P4`/`S6` `best_of_n` runs all `N` samples on `L1`–`L3` (not just `L0`).
   - Fixed duplicate trace `step` on mid-self-consistency (`S8`) budget denial in `src/aec/harness.py` via `pending_unlogged` tracking.
   - Instantiated `StrictBudgetController` per strategy inside `aec run --strategy all` (`src/aec/cli.py`) so earlier strategies cannot exhaust `max_total_usd` for later strategies, and aligned `SqlDeployableVerifier` default `agreement_threshold` to `0.66`.
   - Synced `docs/RESULTS.md` (`price_as_of: 2026-11-28` in `configs/levels.yaml`, `TODO_SET` in `configs/experiments.yaml`).
   - **All Stage 9 items now resolved (2026-11-29)**:
     - Multi-dataset DB routing (`--bird-db-dir` + `resolve_task_db_path` in `cli.py`, `sql_oracle.py`, `sql_deployable.py`) so Spider + BIRD + `custom_heldout` run together with zero false `blocked` errors.
     - Live `escalate(reason, required_level)` tool declaration & parsing wired across `GeminiExecutor`, `AnthropicExecutor`, and `OpenAIExecutor` (`enable_escalate_tool` on `Context` + `_target_level` jump in `SelfEscalatePolicy`), and `CONFIDENCE: <float>` elicitation added to `SYSTEM_PROMPT` for `H4`.
     - Automated `H1`–`H5` statistical verdicts, extended latency/cost percentiles (`p50`/`p99` latency, `p95` cost), escalation precision/recall, full `wasted_cost` (including failed `retry`/`best_of_n`), and `public` vs. `custom_heldout` split wired into `report.py`.
     - Included `model`, `max_output_tokens`, `temperature` in cache keys, seeded `StrictBudgetController` from prior `traces.db` spend on resume, made `TraceLogger.mark_task_final` $O(1)$ append-only, added `--seed` override + `[min_cost, max_cost]` range in `cli.py`, and released retry semaphores during backoff.
     - Verified by `tests/test_review_fixes.py`: `33 passed`, `mypy --strict` & `ruff` clean.

## M5 Live Evaluation & Project Completion (2026-11-29)

- **CLI & Provider Fixes**:
  - Fixed `aec prepare-data` to check for actual Spider/BIRD raw files instead of directory existence (`tests/test_review_fixes.py`).
  - Added `openrouter`, `groq`, and `klio` (`https://api.klio.tech/v1`) provider adapters in `src/aec/executor/factory.py` and `OpenAIExecutor`, plus `Retry-After` / `XmYs` / `ms` backoff parsing in `src/aec/executor/retry.py`.
- **Live Dev & Frozen Test Runs (`klio-heldout-dev` & `klio-heldout-test`)**:
  - Executed all 9 strategies (`S1`–`S8`) on `dev` (`n=32`) and once on the frozen `test` split (`n=76`, `--final`, total test spend `$0.8353`).
  - Updated `docs/RESULTS.md`, `README.md`, and `PRD.md` with measured 95% CIs, `H1`–`H5` verdicts, Pareto plot link, failure analysis, and limitations.
  - Verified `ruff check .`, `ruff format --check`, `mypy src`, and `pytest -q` (`36 passed`).


