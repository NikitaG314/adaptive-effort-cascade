# AGENTS.md

Instructions for the AI coding agent working on this repository. Read this file fully before any change. Then read `PRD.md`, `ARCHITECTURE.md`, `EVAL_PLAN.md`, and work through `TASKS.md` in order.

## 1. Project in one paragraph

`aec` (Adaptive Effort Cascade) is a Python library plus an evaluation harness. It runs an LLM agent through an escalation ladder (cheap model / low effort -> stronger effort -> stronger model -> scaffolding) controlled by an objective verifier and a budget controller. The v1 domain is text-to-SQL. The project exists to measure, with statistical rigor, the cost/quality tradeoff of cascades versus fixed-model baselines, and to be a portfolio-grade artifact (reproducible, tested, documented). A reusable skill (`skill/`) is shipped alongside.

## 2. Stack and commands

- Python 3.12, `uv` for env and dependencies.
- Libraries: provider SDKs as configured (e.g. `anthropic`, `openai`, `google-genai`), `pydantic>=2`, `pyyaml`, `typer` (CLI), `numpy`, `scipy`, `pandas`, `matplotlib`, `pytest`, `pytest-asyncio`, `ruff`, `mypy`.
- SQLite via stdlib `sqlite3`.

```
uv sync
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run pytest -q                       # must pass without network and without API keys
uv run aec run --config configs/experiments.yaml --split dev --strategy S4
uv run aec report --run-id <id>
uv run aec estimate --config configs/experiments.yaml   # cost estimate, no API calls
```

Implement the CLI exactly with these command names.

## 3. Repository layout

```
configs/            levels.yaml, policies.yaml, experiments.yaml
src/aec/
  models.py         pydantic data models (see ARCHITECTURE.md)
  config.py         YAML loading and validation
  executor/         base.py, factory.py, anthropic.py, openai.py, mock.py (plus optional provider adapters)
  verifier/         base.py, sql_oracle.py, sql_deployable.py
  router/           base.py, static.py, fixed.py
  policy/           base.py, cascade.py, selfescalate.py, scaffolding.py
  budget.py
  cost.py
  trace.py          JSONL + SQLite writer
  cache.py          response cache
  harness.py        runs strategies over a split
  stats.py          bootstrap, McNemar, non-inferiority
  report.py         tables + Pareto plot
  cli.py
data/               loaders only; datasets are NOT committed
results/            traces, cache, reports (gitignored except examples)
tests/
skill/              SKILL.md and references (see TASKS.md M5)
docs/               DESIGN.md, RESULTS.md
```

## 4. Hard rules

1. No model names, prices, or provider parameters in code. They live only in `configs/levels.yaml`. Code treats `request_params` as an opaque dict passed to the provider.
2. Do not invent API parameter names (effort, thinking budget, etc.). Verify against current official provider documentation. If you cannot verify, leave the field as `TODO_VERIFY` in the config and make the Executor raise a clear error when it is used.
3. Do not invent prices. `price_*` fields in `levels.yaml` must be filled from the official pricing page, with `price_as_of` date. Until filled, `aec estimate` and `aec run` must refuse to run on real executors.
4. Unit tests never touch the network. Use `MockExecutor` with scripted outputs and usage.
5. Every LLM call goes through an `Executor`, and every call is preceded by `BudgetController.authorize(...)`. There is no other path.
6. Every attempt is written to the trace (see ARCHITECTURE.md section 8) before the next step starts.
7. Cost is computed from actual usage returned by the provider: input, output (including thinking tokens as billed), cache read, cache write. Never estimate cost after the fact from text length.
8. The test split is frozen. `data/splits.json` stores task ids and a SHA-256 of the dev configs. The harness refuses `--split test` unless `--final` is passed AND the config hash matches the frozen one. Never loosen this check.
9. Oracle and deployable verifiers are strictly separated. The deployable verifier must not import or receive ground-truth fields. Enforce with a test that runs it on tasks whose ground truth is replaced by a sentinel that raises on access.
10. SQL execution sandbox: open SQLite read-only (`file:...?mode=ro`, `uri=True`), statement timeout, row cap, reject anything that is not a single SELECT/WITH statement. Never execute model SQL against a writable connection.
11. Secrets only via environment. Never log or commit keys, never print full request headers.
12. Datasets (Spider, BIRD) are not committed. Provide download/prepare scripts and document licenses.
13. Reproducibility: all randomness takes an explicit seed. The response cache key is `sha256(task_id, level_id, prompt_hash, attempt_index, seed, request_params)`. A re-run with a warm cache makes zero API calls.
14. Budget caps (`max_total_usd`, `max_usd_per_task`, `max_escalations`, `max_wall_seconds_per_task`) are mandatory in experiment configs. A run without them must fail validation.
15. Do not add features outside `PRD.md` scope. If something seems necessary, record it in `docs/OPEN_QUESTIONS.md` and continue.
16. Use @ponytail for write less code, also use context7 to check latest versions.
## 5. Code conventions

- Full type hints, `mypy --strict` clean on `src/`.
- `ruff` default rules plus `I` (imports), `B`, `UP`.
- Pydantic models are frozen where practical.
- Async I/O for provider calls with a configurable concurrency limit and retry with exponential backoff on 429/5xx. Retries of transport errors are not "attempts" and are not escalations.
- Small modules, no global state, dependency injection via constructors.
- Docstrings only where behavior is non-obvious. No commented-out code.

## 6. Workflow

1. Take the next unchecked task in `TASKS.md`.
2. Write tests first or together with the code.
3. Run lint, types, tests. All green before moving on.
4. Check the task box and add a one-line note on any deviation.
5. At the end of each milestone, run its acceptance command and paste the output summary into `docs/PROGRESS.md`.

## 7. Definition of done (project)

See `PRD.md` section 9. Do not declare the project done until every item is satisfied and evidenced in `docs/RESULTS.md`.

## 8. When uncertain

Prefer the more conservative interpretation (stricter verification, stricter budget, less spend). Write the assumption in `docs/OPEN_QUESTIONS.md`. Never guess provider API details or prices.
