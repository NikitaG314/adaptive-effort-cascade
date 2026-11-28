# PRD: Adaptive Effort Cascade (aec)

Version 1.0. Type: portfolio project (AI Engineer) with a reusable skill.

## 1. Problem

LLM agents use a fixed model and effort for every task. Easy tasks waste money on strong settings; hard tasks fail on weak settings. A cascade that escalates effort only when an objective signal indicates failure can reduce cost, but the claim must be measured, not assumed.

## 2. Goal

Measure whether an escalation cascade controlled by an objective verifier reaches quality statistically non-inferior to "always strongest" at materially lower cost, on text-to-SQL. Ship the library, the harness, the report, and a skill that teaches how to apply the pattern.

## 3. Success criteria

| ID | Criterion | Threshold |
|---|---|---|
| SC1 | Accuracy of cascade vs. S2 (always strongest) | Non-inferior, margin 2 pp, one-sided 95% (see EVAL_PLAN.md) |
| SC2 | Mean cost per task vs. S2 | Reduction >= 40% (95% CI reported) |
| SC3 | p95 latency vs. S2 | <= 2x |
| SC4 | Reproducibility | Single command reproduces all tables from cache with zero API calls |
| SC5 | Honesty | All hypotheses reported as confirmed / refuted / inconclusive with CIs. Missing thresholds are reported, not hidden |

Failing SC1 or SC2 does not fail the project; an analyzed negative result is an accepted outcome.

## 4. Hypotheses

| ID | Hypothesis |
|---|---|
| H1 | Cascade with verifier (S4) meets SC1 and SC2 |
| H2 | Raising effort on the same model before switching model is more cost-efficient than switching model immediately (S4 vs S7) |
| H3 | Cascade with self-escalation tool and no verifier signal (S5 without verifier) does not beat the static router (S3) |
| H4 | Verbalized confidence is a weak predictor of error (AUROC reported) |
| H5 | Share of tasks solved at lower levels correlates with dataset difficulty labels |

## 5. Scope

In scope: ladder of 4 levels, policies P0-P4 and P2b, oracle and deployable SQL verifiers, budget controller, tracing, cost accounting, response cache, eval harness, statistics, report, CLI, skill.

Out of scope: SaaS router, training a router model, fine-tuning, multi-agent systems, UI beyond a static report, domains other than text-to-SQL (JSON extraction is an optional stretch, not required).

## 6. Functional requirements

| ID | Requirement |
|---|---|
| FR1 | Load levels, policies, and experiments from YAML with schema validation (pydantic) |
| FR2 | `Executor` interface with multi-provider implementations (e.g. Anthropic, OpenAI/OpenAI-compatible, Google) and a scriptable Mock |
| FR3 | `Verifier` interface; `SqlOracleVerifier` (execution accuracy vs gold) and `SqlDeployableVerifier` (no gold) |
| FR4 | `Router` interface; `FixedRouter(level)` and `StaticRouter` (difficulty classifier, rule-based first) |
| FR5 | `EscalationPolicy` interface; implementations: Fixed (P0), StaticRoute (P1), Cascade (P2, P2b), SelfEscalate (P3), CascadeScaffold (P4) |
| FR6 | `BudgetController` enforcing tokens, USD, wall time, escalation count per task and USD per run |
| FR7 | Cost accounting from actual provider usage with config prices and `price_as_of` |
| FR8 | `TraceLogger`: JSONL per attempt plus SQLite index; schema in ARCHITECTURE.md |
| FR9 | Response cache with deterministic keys; warm-cache re-run makes zero calls |
| FR10 | Harness runs strategies S1-S8 over a split with concurrency limit, resumable after interruption |
| FR11 | Stats: bootstrap CIs, McNemar, paired bootstrap, non-inferiority test, calibration AUROC |
| FR12 | Report: metrics table with CIs, per-difficulty breakdown, Pareto plot (cost vs accuracy), escalation funnel, wasted spend |
| FR13 | CLI: `run`, `estimate`, `report`, `freeze`, `prepare-data` |
| FR14 | Skill package under `skill/` per TASKS.md M5 |

## 7. Non-functional requirements

- NFR1: tests run offline in under 60 s.
- NFR2: `mypy --strict` and `ruff` clean.
- NFR3: a full dev run is resumable; killing the process loses at most in-flight tasks.
- NFR4: no secrets in logs.
- NFR5: results include the run's config hash, git commit, date, and price_as_of.

## 8. Deliverables

1. Repository with code, tests, CI (GitHub Actions: lint, types, tests on Mock).
2. `docs/DESIGN.md`, `docs/RESULTS.md`, `README.md`.
3. Frozen configs and traces for the final test run (traces can be compressed).
4. `skill/` package.

## 9. Definition of done

- [ ] FR1-FR14 implemented and tested.
- [ ] S1-S8 run end-to-end on dev, then once on test with `--final`.
- [ ] `docs/RESULTS.md` contains: metrics table with 95% CIs, Pareto plot, non-inferiority result, H1-H5 verdicts, per-difficulty breakdown, limitations (contamination, oracle vs deployable gap, prices and model versions as of date).
- [ ] `aec report` regenerates RESULTS tables from traces with zero API calls.
- [ ] CI green.
- [ ] README: result summary in first 10 lines, reproduction commands, links to DESIGN and RESULTS.
- [ ] Skill passes its scenarios (TASKS.md M5).
