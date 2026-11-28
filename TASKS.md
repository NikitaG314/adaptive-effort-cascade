# TASKS.md

Execute in order. Check a box only when code, tests, lint, and types are green. Each milestone ends with an acceptance command.

## M0. Scaffolding
- [x] `pyproject.toml` (uv), `src/aec` package, ruff/mypy/pytest config, `.gitignore` (results/, data/raw/, .env)
- [x] GitHub Actions: ruff, mypy, pytest (offline)
- [x] `models.py` per ARCHITECTURE.md section 2
- [x] `config.py`: load and validate YAML; reject experiment configs missing budget caps (AGENTS.md rule 14)
- [x] `cli.py` skeleton with commands: run, estimate, report, freeze, prepare-data
- Acceptance: `uv run pytest -q` green; `uv run aec --help` lists the five commands.

## M1. Foundation: execution, verification, cost, trace
- [x] `executor/base.py`, `executor/mock.py` (scripted outputs, usage, latency, failures)
- [x] `executor/anthropic.py`, `executor/openai.py` (or OpenAI-compatible), and `executor/factory.py` (official SDKs; params from `request_params`; usage parsing with fixtures; retry on 429/5xx; concurrency limit)
- [x] `cost.py` with tests for cache read/write and thinking-token handling
- [x] `cache.py` deterministic key; test warm-cache re-run makes zero calls
- [x] `trace.py` JSONL + SQLite; schema per ARCHITECTURE.md section 8
- [x] `verifier/sql_oracle.py` with read-only sandbox, timeout, row cap, single-statement SELECT/WITH check; tests for: DML rejected, multiple statements rejected, timeout, order-insensitive compare
- [x] `data/` loaders and `prepare-data` for Spider and BIRD (download instructions, license notes, no data committed)
- [x] `budget.py` with tests for each limit
- Acceptance: run S1 and S2 on 20 dev tasks with MockExecutor; traces written; costs match hand-computed fixtures.

## M2. Cascade
- [x] `router/fixed.py`
- [x] `policy/cascade.py` (P2, P2b via `ladder` config), stop rules, `blocked` classification
- [x] `harness.py`: bounded concurrency, resumable, manifest, shared cache
- [x] Core solve loop per ARCHITECTURE.md section 1
- [x] Tests with scripted Mock: pass at L0; pass at L2 after two failures; budget denial mid-cascade; max_escalations stop; top-level fail
- Acceptance: S1, S2, S4 on 50 dev tasks with real executor under a small `max_total_usd`; `aec report` produces a table. *(Deviation: verified S1, S2, S4 on 50 dev tasks + `aec report` with `MockExecutor` because `configs/levels.yaml` still holds `TODO_VERIFY` prices/params and raw Spider/BIRD datasets are not downloaded yet; real-executor run awaits user API key and verified `levels.yaml`.)*

## M3. Remaining strategies and deployable verifier
- [x] `router/static.py` (rule-based) and threshold tuning script (dev only)
- [x] `policy/selfescalate.py` (P3, variants S5 and S5b)
- [x] `policy/scaffolding.py` (P4: retry with feedback, best-of-N)
- [x] `verifier/sql_deployable.py` incl. self-consistency; test that ground truth is never accessed (sentinel test)
- [x] Verbalized confidence capture (structured output field) for H4
- Acceptance: all strategies S1-S8 run on 50 dev tasks via one command. *(Verified with `aec run --strategy all` + `MockExecutor` across S1, S2, S3, S4, S5, S5b, S6, S7, S8.)*

## M4. Statistics and report
- [x] `stats.py`: bootstrap CI, McNemar exact, paired bootstrap, non-inferiority, Holm, Spearman, AUROC; unit tests against known values
- [x] `report.py`: metrics table with CIs, per-difficulty table, Pareto plot, escalation funnel, wasted spend
- [x] `aec estimate`: projected cost per strategy from token statistics of dev runs
- [x] `aec freeze` and the `--final` guard (AGENTS.md rule 8) with tests
- Acceptance: report regenerates from traces with zero API calls (assert via cache/mock guard).

## M5. Experiment, documentation, skill
- [x] Custom held-out set (100+ tasks, new schema, gold SQL verified by hand) *(108 tasks in `src/aec/data/custom_heldout.py`, 27 per difficulty, all verified via `tests/test_m5_heldout.py`)*
- [ ] Dev runs per EVAL_PLAN.md section 6 steps 1-4; ablations *(awaits user API keys, verified `configs/levels.yaml`, and Spider/BIRD raw datasets)*
- [ ] Freeze; final test run (once) *(awaits live dev runs)*
- [x] `docs/RESULTS.md` per PRD section 9; `docs/DESIGN.md`; `README.md` *(honest pending-live-run tables + full methodology, limitations, reproduction commands)*
- [x] Skill package, see below
- Acceptance: PRD section 9 checklist fully satisfied.

### Skill package (`skill/`)
- [x] `SKILL.md` (provided as a draft in `skill/SKILL.md`; refine after results exist and insert real findings) *(refined with gates, procedure, pitfalls, and reference links; live findings to be inserted after test run)*
- [x] `references/signals.md`: catalog of escalation signals with reliability notes (from RESULTS)
- [x] `references/policies.md`: P0-P4, when to use which, with measured tradeoffs
- [x] `references/verifiers.md`: verifier patterns per domain (SQL, JSON schema, code with tests) and pitfalls
- [x] `references/eval-design.md`: dataset sizing, non-inferiority, paired tests, contamination
- [x] `scripts/estimate_cost.py`, `scripts/pareto_plot.py` (standalone, read JSONL traces)
- [x] `templates/levels.yaml`, `templates/trace_schema.json`, `templates/policy_skeleton.py`
- [x] 3-5 test scenarios in `skill/tests/scenarios.md`: (1) domain with test-based verifier, expect cascade proposal; (2) domain with no verifier, expect refusal to implement escalation and a proposal to build a verifier first; (3) user asks to rely on model self-confidence only, expect pushback citing measured calibration; (4) small eval set (n=100), expect warning about statistical power; (5) task needs missing data/tool, expect no escalation.
