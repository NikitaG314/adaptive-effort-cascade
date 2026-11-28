# Adaptive Effort Cascade (`aec`) — System Design

## 1. Purpose and Core Thesis

LLM agents typically run every request at a fixed model and fixed reasoning effort. Easy requests overpay for frontier compute; hard requests fail silently on small models. **Adaptive Effort Cascade (`aec`)** is a Python library and reproducible evaluation harness designed to test whether an **objective-verifier-controlled escalation ladder** achieves quality statistically non-inferior to "always strongest" (`S2`) at materially lower mean cost on text-to-SQL.

Two architectural gates govern the entire system:

1. **Gate 1 — Objective Verifier First**: Escalation is driven by deterministic execution signals (`SqlOracleVerifier` as an upper-bound reference, `SqlDeployableVerifier` for production-safe control). Verbalized confidence and self-escalation tool calls are logged as auxiliary or experimental signals (`H3`, `H4`), never trusted as standalone production verifiers.
2. **Gate 2 — Compute-Fixable Failures Only**: Failures caused by missing data, missing schemas, or unavailable databases are classified as `blocked` (`is_blocked_failure`) and terminate immediately with zero escalations rather than burning budget at higher tiers.

---

## 2. End-to-End Execution Architecture

```text
Task
 └─▶ Router.route(task) ──▶ start level_id (L0..L3)
      └─▶ loop (step = 0, 1, ...):
           1. Executor.estimate(task, level, context) ──▶ PlannedCall (upper-bound USD)
           2. BudgetController.authorize(state, planned)
                └─ deny ──▶ finalize(budget_exceeded) + update last trace row
           3. ResponseCache.get(sha256_key)
                ├─ hit  ──▶ reuse Attempt (cache_hit=True, $0 real budget spent)
                └─ miss ──▶ await Executor.run(...) ──▶ budget.record(cost) + cache.put(...)
           4. Verifier.check(task, sql) ──▶ VerifierResult
                (if SqlDeployableVerifier & self_consistency_k > 1: run k-1 extra
                 authorized/cached/traced samples and score check_consistency)
           5. EscalationPolicy.next(state) ──▶ Action(stop | retry | best_of_n | escalate)
           6. TraceLogger.log(TraceRecord) ──▶ traces.jsonl + SQLite attempts
                (always persisted BEFORE the next step starts)
           7. If stop ──▶ score oracle_correct + return TaskResult
```

### Key Invariants
- **Single Provider Boundary**: Every LLM call flows through an `Executor` preceded by `BudgetController.authorize(...)` (`src/aec/harness.py`). There is no bypass path.
- **Zero Hardcoded Model Names or Prices**: All model IDs, provider names, opaque `request_params`, and per-million-token prices live strictly in `configs/levels.yaml`. Real executors raise `ValueError` if any `TODO_VERIFY` placeholder remains (`src/aec/cost.py`, `src/aec/executor/retry.py`).
- **Prompt Cache Preservation**: `SYSTEM_PROMPT` is kept byte-identical across attempts so provider prompt caching (`cache_read` / `cache_write`) remains valid whenever retries or effort increases stay on the same model. Switching models naturally invalidates provider prompt cache, and re-paid input tokens are accounted for in actual billed usage.

---

## 3. Module Breakdown

| Module | Responsibility | Key Contracts / Guarantees |
|---|---|---|
| `models.py` | Frozen Pydantic v2 domain models | `LevelConfig`, `Task`, `Usage`, `Attempt`, `VerifierResult`, `State`, `Action`, `TaskResult`, `PlannedCall`, `Context` |
| `config.py` | YAML loading and schema validation | Rejects experiment configs missing any of the 5 mandatory budget caps (`max_total_usd`, `max_usd_per_task`, `max_escalations`, `max_attempts_per_task`, `max_wall_seconds_per_task`) |
| `executor/` | Provider adapters + factory + retry | `factory.py` resolves `anthropic`, `openai`, `openai_compatible` (via `OPENAI_BASE_URL`), and `mock`; `retry.py` applies bounded `asyncio.Semaphore` concurrency and exponential backoff on 429/5xx (transport retries are neither attempts nor escalations) |
| `cost.py` | Exact usage-based USD accounting | Computes cost from provider-reported `tokens_in`, `tokens_out`, `tokens_thinking`, `cache_read`, `cache_write`; avoids double-counting when `output_tokens` already includes reasoning tokens (verified via `ctx7` against `anthropic-sdk-python` and `openai-python`) |
| `budget.py` | Pre-call budget enforcement | `StrictBudgetController` checks attempts, escalations, wall time, per-task USD, and run-total USD before every call; rejects `TODO_SET` |
| `cache.py` | Deterministic response cache | SQLite store keyed by `sha256(task_id \| level_id \| prompt_hash \| attempt_index \| seed \| request_params_hash)`; shared across strategies so `S4` reuses `S1` L0 calls; warm re-runs make 0 API calls |
| `trace.py` | Append-only JSONL + SQLite mirror | Writes every attempt to `results/<run_id>/traces.jsonl` and `traces.db` (`attempts` table); task-level metrics are always computed by SQL rollups, never stored as mutable aggregates |
| `verifier/` | Strictly separated SQL verifiers | `SqlOracleVerifier` compares against `gold_sql` in a read-only SQLite sandbox; `SqlDeployableVerifier` never reads `gold_sql` (enforced by a sentinel-property test) |
| `router/` | Initial level selection | `FixedRouter` (P0/P2/P3/P4) and rule-based `StaticRouter` (P1) with dev-only grid search (`tune_static_thresholds`) |
| `policy/` | Escalation decision logic | `FixedPolicy` (P0/P1), `CascadePolicy` (P2/P2b via `ladder`), `SelfEscalatePolicy` (P3/P3b), `CascadeScaffoldPolicy` (P4: feedback retry → `best_of_n` → escalate) |
| `harness.py` | Concurrent, resumable runner | Skips finalized `(run_id, task_id, strategy)` rows on resume, writes `manifest.json`, and enforces `--split test` freeze guard |
| `stats.py` | Statistical inference suite | Vectorized percentile bootstrap CIs, exact McNemar, paired bootstrap differences & cost reduction, one-sided 95% non-inferiority, Holm-Bonferroni, Spearman, exact Mann-Whitney U AUROC |
| `report.py` | Offline report & Pareto plot | Queries `traces.db` with zero API calls to produce `summary.md` (95% CIs, wasted spend, funnel, per-difficulty breakdown) and `pareto.png` |
| `data/` | Dataset loaders + held-out builder | Spider/BIRD normalizers (no raw data committed) plus `custom_heldout.py` generating 108 hand-verified logistics SQL tasks across 8 tables |

---

## 4. Security and Experimental Integrity Controls

### 4.1 Read-Only SQLite Sandbox (`src/aec/verifier/sql_oracle.py`)
Model-generated SQL is untrusted input. Every execution passes through `execute_readonly_sqlite`:
1. **Markdown extraction & single-statement validation**: Strips optional code fences, strips SQL comments and string literals before scanning, rejects multiple statements (`;`), requires a leading `SELECT` or `WITH`, and rejects all DML/DDL/admin keywords (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `REPLACE`, `TRUNCATE`, `ATTACH`, `DETACH`, `PRAGMA`, `VACUUM`, `REINDEX`).
2. **Read-only URI connection**: Opens SQLite strictly with `sqlite3.connect(f"file:{path}?mode=ro", uri=True)`.
3. **Timeout and row cap**: Installs `conn.set_progress_handler` against a monotonic deadline (`timeout_s`) to abort runaway recursive CTEs, and caps fetched rows at `row_cap`.
4. **Result comparison**: Multiset comparison (`collections.Counter`) by default; switches to exact ordered list comparison only when `gold_sql` contains a top-level `ORDER BY` outside parentheses.

### 4.2 Oracle vs. Deployable Separation
- `SqlOracleVerifier` is always used to compute final `oracle_correct` for reporting across `S1`–`S8` and to drive `S4`–`S7` as an upper-bound ceiling.
- `SqlDeployableVerifier` drives `S8` without ever reading `task.gold_sql`. It validates syntax, read-only execution, `require_non_empty`, and optional `k`-sample self-consistency (`check_consistency`). Each extra sample is billed, cached, and traced identically to a primary attempt.

### 4.3 Frozen Test Split Guard (`AGENTS.md` Rule 8)
`aec freeze` stratifies tasks by difficulty using `experiment.seed` and writes `dev`, `test`, and `config_hash = sha256(experiment, levels, policies)` to `data/splits.json`. `check_frozen_test_guard` refuses `--split test` unless **both** `--final` is passed **and** the current `config_hash` matches the frozen hash byte-for-byte.

---

## 5. Statistical Design (`src/aec/stats.py`)

All uncertainty estimates resample over **tasks** with an explicit fixed seed (`n_resamples = 10,000` for final reporting):
- **Primary Hypothesis (`H1` / `SC1` + `SC2`)** — pre-registered, no multiple-comparison penalty:
  - **Non-inferiority (`SC1`)**: Paired bootstrap of $d = \text{acc}(S4) - \text{acc}(S2)$. Non-inferior iff the lower bound of the one-sided 95% CI (5th percentile of bootstrap replicates) exceeds $-0.02$ ($-2$ pp).
  - **Cost reduction (`SC2`)**: Paired bootstrap of $1 - \overline{\text{cost}}(S4) / \overline{\text{cost}}(S2)$. Claim "at least 40% reduction" only if the lower bound of the two-sided 95% CI is $\ge 0.40$.
- **Exploratory Pairwise Comparisons (`H2`, `H3`)**: Exact two-sided McNemar test (`scipy.stats.binomtest`) on discordant accuracy pairs and paired bootstrap on cost/latency differences, adjusted via step-down **Holm-Bonferroni** (`holm_correction`).
- **Calibration (`H4`)**: Exact AUROC via Mann-Whitney U with average-rank tie handling (`compute_auroc`) evaluating verbalized confidence against error indicators.
- **Difficulty Monotonicity (`H5`)**: Spearman rank correlation (`spearman_correlation`) between ordinal difficulty rank and L0 pass rate.
