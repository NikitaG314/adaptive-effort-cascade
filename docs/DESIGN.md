# Adaptive Effort Cascade (`aec`) — System Design

## 1. Purpose, Non-Goals, and Core Thesis

LLM agents typically run every request at a fixed model and reasoning effort. Easy requests waste budget on strong models; hard requests fail or produce undetected wrong SQL on weak settings. **Adaptive Effort Cascade (`aec`)** is a Python library and reproducible evaluation harness that tests whether an objective-verifier-controlled escalation ladder achieves quality statistically non-inferior to an always-strongest baseline (`S2`) at materially lower mean cost on text-to-SQL.

- **Baseline Specs**: [PRD.md](../PRD.md) (`SC1`–`SC3`, `H1`–`H5`), [ARCHITECTURE.md](../ARCHITECTURE.md) (`L0`–`L3`, `P0`–`P4`/`P2b`/`P3b`, `S1`–`S8`), [EVAL_PLAN.md](../EVAL_PLAN.md) (statistical protocol), and [RESULTS.md](RESULTS.md) (run status and outcomes).
- **Quick Legend**: `L0`–`L3` = 4-tier model/effort ladder; `S1`/`S2` = fixed `L0`/`L3`; `S3` = rule-based static router (`P1`); `S4`–`S7` = oracle-driven cascades (`P2`, `P3`, `P4`, `P2b`); `S5b` = tool-only self-escalation with no verifier (`P3b`); `S8` = deployable-verifier cascade (`P2`).

Three architectural gates govern the system:

1. **Gate 1 — Objective Verifier First (with Measured Recall & False-Pass Rate)**: Escalation is driven by deterministic execution signals (`SqlOracleVerifier` as an offline reference, `SqlDeployableVerifier` for production-safe control). Partial/deployable verifiers (`S8`) are audited on `dev` against the oracle for **false-pass rate** (`False-Pass (%)`) and **escalation recall** (`Esc. Recall (%)`). Verbalized confidence and self-escalation tool calls are logged only as auxiliary/experimental signals (`H3`, `H4`).
2. **Gate 2 — Compute-Fixable Failures Only**: Deterministic environment/permission blockers (`BLOCKED:`, `unable to open database`, `permission denied`, `access denied`, `missing tool`, empty schema) are classified as `blocked` and terminate immediately with zero escalations.
3. **Gate 3 — Latency & Economic Break-Even Pre-Check**: Sequential escalation multiplies tail latency (`p95`/`p99`) and only saves money when the `L0` solve rate satisfies `p0 > (c0 + v) / c_top` (`break_even_l0_pass_rate` in `cost.py`, reported by `aec estimate` and `aec report`).

### 1.1 Non-Goals
Per [PRD.md](../PRD.md) §5, `aec` intentionally excludes: learned or fine-tuned routing classifiers, model fine-tuning, multi-agent orchestration, domains outside text-to-SQL, and an interactive web UI beyond static Markdown reports and plots.

---

## 2. End-to-End Execution Architecture

```text
Task
 └─▶ Router.route(task) ──▶ start level_id (L0..L3)
      └─▶ loop (step = 0, 1, ...):
           1. ResponseCache.get(sha256_key)
                ├─ hit  ──▶ reuse Attempt (cache_hit=True, $0 real budget spent)
                └─ miss ──▶ Executor.estimate(task, level, context) ──▶ PlannedCall
                             └─ BudgetController.authorize(state, planned)
                                  ├─ deny ──▶ log/finalize(budget_exceeded)
                                  └─ ok   ──▶ await Executor.run(...) ──▶ budget.record + cache.put
           2. Verifier.check(task, sql) ──▶ VerifierResult
                (if SqlDeployableVerifier & primary passed & self_consistency_k > 1:
                 harness runs up to k-1 extra cached/authorized/traced samples
                 and passes all outputs to SqlDeployableVerifier.check_consistency)
           3. Gate 2 / Policy: if blocked ──▶ stop(blocked); else EscalationPolicy.next(state)
           4. If terminal ──▶ score oracle_correct (if oracle_verifier present)
           5. TraceLogger.log(TraceRecord) ──▶ traces.jsonl + SQLite attempts
```

### 2.1 Key Invariants
- **Single Provider Boundary**: Every uncached LLM call flows through an `Executor` preceded by `BudgetController.authorize(...)` ([harness.py](../src/aec/harness.py)). Checking `ResponseCache.get` before `authorize` ensures `$0` warm-cache replays are never blocked by tight run budgets (`PRD.md` SC4).
- **Zero Hardcoded Model Names or Prices**: Model IDs, providers, opaque `request_params`, and per-million-token prices live only in [levels.yaml](../configs/levels.yaml). Upfront checks in [cli.py](../src/aec/cli.py), [cost.py](../src/aec/cost.py), and [retry.py](../src/aec/executor/retry.py) refuse to run real executors if any `TODO_VERIFY` placeholder remains.
- **Prompt Cache Preservation & Sanitized Feedback**: `SYSTEM_PROMPT` and tool schemas are kept byte-identical across attempts on the same model (note: changing thinking/reasoning parameters may invalidate message-prefix cache on some providers; verify against current provider docs). `format_feedback` passes `VerifierResult.detail` through `sanitize_verifier_detail` (stripping control characters and bounding length to 240 chars) and never echoes raw database cell payloads into prompts.
- **Single-Process Write Serialization**: Within the single-process async runner, `TraceLogger` and `ResponseCache` writes execute synchronously on the event loop thread without interleaving.

---

## 3. Module Breakdown

| Module | Responsibility | Key Contracts / Guarantees |
|---|---|---|
| `models.py` | Frozen Pydantic v2 domain models | `LevelConfig`, `Task`, `Usage`, `Attempt`, `VerifierResult`, `State`, `Action`, `TaskResult`, `PlannedCall`, `Context` (schemas in [ARCHITECTURE.md](../ARCHITECTURE.md) and `src/aec/models.py`) |
| `config.py` | YAML loading and schema validation | Rejects experiment configs missing any of the 5 mandatory budget caps (`max_total_usd`, `max_usd_per_task`, `max_escalations`, `max_attempts_per_task`, `max_wall_seconds_per_task`) |
| `executor/` | Provider adapters + factory + retry | Resolves `google`/`gemini` (`GeminiExecutor`), `anthropic`, `openai`, `openai_compatible` (`OPENAI_BASE_URL`), and `mock`; applies bounded concurrency and exponential backoff on 429/5xx |
| `cost.py` | Usage-based USD accounting | Computes cost from provider-reported usage; `thinking_billed_separately=False` for Anthropic/OpenAI (included in output tokens) and `True` for Gemini (`thoughts_token_count` billed separately), verified against provider SDK fixture tests |
| `budget.py` | Pre-call budget enforcement | `StrictBudgetController` enforces attempt, escalation, wall-time, per-task USD, and run-total USD caps; rejects `TODO_SET` (unpopulated budget placeholders in [experiments.yaml](../configs/experiments.yaml)) |
| `cache.py` | Deterministic response cache | SQLite store keyed by `sha256(task_id \| level_id \| prompt_hash \| attempt_index \| seed \| request_params_hash)`; shared across strategies when cache keys match; warm re-runs make 0 API calls |
| `trace.py` | Dual-sink attempt logger | Writes every attempt to `traces.jsonl` and SQLite `attempts` table; step-0 budget denials log `budget_exceeded_before_first_attempt`; task-level metrics are computed by SQL rollups |
| `verifier/` | Strictly separated SQL verifiers | `SqlOracleVerifier` compares against `gold_sql` in the read-only sandbox; `SqlDeployableVerifier` never reads `gold_sql` (enforced by a sentinel-property test) |
| `router/` | Initial level selection | `FixedRouter` and rule-based `StaticRouter` (`P1`) with dev-only threshold tuning |
| `policy/` | Escalation decision logic | `FixedPolicy` (`P0`/`P1`), `CascadePolicy` (`P2`/`P2b`), `SelfEscalatePolicy` (`P3` with verifier; `P3b` tool-only without verifier), `CascadeScaffoldPolicy` (`P4`: retry → `best_of_n` → escalate) |
| `harness.py` | Concurrent, resumable runner | Skips finalized `(run_id, task_id, strategy)` rows on resume, writes `manifest.json`, and enforces `--split test` freeze guard |
| `stats.py` | Statistical inference suite | Percentile bootstrap CIs, exact McNemar, paired bootstrap differences & cost reduction, one-sided 95% non-inferiority, Holm-Bonferroni, Spearman, exact Mann-Whitney U AUROC |
| `report.py` | Offline report & Pareto plot | Queries `traces.db` with zero API calls to produce `summary.md` (95% CIs, wasted spend, funnel, per-difficulty breakdown) and `pareto.png`; `H1`–`H5` hypothesis tests live in `stats.py` |
| `data/` | Dataset loaders + held-out builder | Spider/BIRD normalizers (no raw data committed) plus `custom_heldout.py` generating 108 logistics SQL tasks verified against both SQL verifiers in the read-only sandbox |
| `cli.py` | Typer CLI entrypoints | `run`, `estimate`, `report` (defaults `--bootstrap-resamples 10000`), `freeze`, and `prepare-data` |

---

## 4. Security, Integrity, and Operational Risks

### 4.1 Read-Only SQLite Sandbox (`src/aec/verifier/sql_oracle.py`)
Model-generated SQL is untrusted input. Every execution passes through `execute_readonly_sqlite`:
1. **Path-traversal guard**: `resolve_safe_db_path` rejects `..` / path separators in `db_id` and asserts the resolved path stays inside `db_dir`.
2. **Single-statement validation**: Strips code fences, comments, and string literals, rejects multiple statements (`;`), requires leading `SELECT`/`WITH`, and rejects DML/DDL/admin keywords.
3. **Read-only URI + C-level authorizer**: Opens SQLite with URL-encoded `file:<path>?mode=ro` (`uri=True`) and installs `conn.set_authorizer` allowing only `SQLITE_SELECT`, `SQLITE_READ`, `SQLITE_FUNCTION`, and `SQLITE_RECURSIVE`.
4. **Timeout, row cap, and comparison**: Aborts runaway queries via monotonic `set_progress_handler`, caps rows at `row_cap`, and uses multiset comparison unless `gold_sql` has a top-level `ORDER BY`.

### 4.2 Oracle vs. Deployable Separation
- `SqlOracleVerifier` computes final `oracle_correct` across all strategies `S1`–`S8` (including `S5b`) and drives `S4`–`S7` (excluding `S5b`, which uses no verifier) as an upper-bound ceiling.
- `SqlDeployableVerifier` drives `S8` without ever reading `task.gold_sql`, validating syntax, read-only execution, `require_non_empty`, and optional `k`-sample self-consistency (`check_consistency`) orchestrated by the harness.

### 4.3 Frozen Test Split Guard ([AGENTS.md](../AGENTS.md) Rule 8)
`aec freeze` stratifies tasks by difficulty using `experiment.seed` and writes `dev`, `test`, and `config_hash = sha256(experiment, levels, policies)` to `data/splits.json`. `check_frozen_test_guard` refuses `--split test` unless both `--final` is passed and `config_hash` matches the frozen hash byte-for-byte.

### 4.4 Operational Risks & Mitigations
- **Latency amplification (`SC3`: p95 ≤ 2× `S2`)**: Sequential escalation (`L0 -> L1 -> L2 -> L3`) and `P4` scaffolding multiply round-trips; mitigated by `max_escalations`, `max_attempts_per_task`, `max_wall_seconds_per_task`, and tracking p50/p95/p99 latency.
- **Concurrent run-budget overshoot**: Under `concurrency > 1`, in-flight tasks pass `authorize()` before `record()` settles spend; keep `max_total_usd` padded by `concurrency * max_usd_per_task` or lower concurrency near tight caps.
- **Deployable verifier false positives**: Valid, non-empty, self-consistent SQL can still be semantically wrong (`S4` vs. `S8` gap); reported explicitly rather than hidden.
- **Secrets**: API keys are read from environment variables only; `.env` and raw datasets are gitignored.

---

## 5. Alternatives Considered

1. **Rule-based `StaticRouter` + verifier cascade vs. trained classifier / LLM-as-router**: Rejected a learned classifier because training data is unavailable upfront (`PRD.md` §5 out of scope) and an LLM router adds an uncached extra hop without an objective correctness check.
2. **Execution + self-consistency deployable verifier vs. LLM-as-a-judge**: Rejected LLM-as-a-judge because judge errors correlate with generator errors and add model cost; deterministic SQLite execution provides a cheap, reproducible signal.
3. **Dual-sink `traces.jsonl` + SQLite `attempts` vs. JSONL-only**: Kept dual-sink so `traces.jsonl` stays portable/streaming-friendly (`skill/scripts/` reads JSONL directly) while `traces.db` supports fast SQL rollups and crash-resume lookups.
4. **Pre-call worst-case `PlannedCall` authorization vs. post-call soft caps**: Chose pre-call worst-case bounds so no single runaway completion can exceed `max_usd_per_task`.

---

## 6. Statistical Design (`src/aec/stats.py`)

All uncertainty estimates resample over tasks with a fixed seed (`n_resamples = 10,000` for final reporting):
- **Primary Hypothesis (`H1` / `SC1` + `SC2`)** — pre-registered, no multiple-comparison penalty:
  - **Non-inferiority (`SC1`)**: Paired bootstrap of $d = \text{acc}(S4) - \text{acc}(S2)$. Non-inferior iff the lower bound of the one-sided 95% CI (5th percentile) exceeds $-0.02$ ($-2$ pp).
  - **Cost reduction (`SC2`)**: Paired bootstrap of $1 - \overline{\text{cost}}(S4) / \overline{\text{cost}}(S2)$. Claim "at least 40% reduction" only if the lower bound of the two-sided 95% CI is $\ge 0.40$.
- **Exploratory Pairwise Comparisons (`H2`, `H3`)**: Exact two-sided McNemar test on discordant accuracy pairs and paired bootstrap on cost/latency differences, adjusted via Holm-Bonferroni.
- **Calibration (`H4`) & Difficulty Monotonicity (`H5`)**: Exact Mann-Whitney U AUROC for verbalized confidence vs. error, and Spearman rank correlation between difficulty rank and `L0` pass rate.
