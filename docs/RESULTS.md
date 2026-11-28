# Adaptive Effort Cascade (`aec`) — Evaluation Results

> **Execution Status: PENDING LIVE PROVIDER RUN (No fabricated metrics).**
> Per `PRD.md` SC5 (Honesty) and `AGENTS.md` Rules 2, 3, and 12, this repository does not invent model pricing, provider parameters, or synthetic API benchmark numbers. The full library, evaluation harness, statistical suite, 108-task custom held-out SQLite benchmark, and offline test suite (`28` automated tests) are implemented and verified. Live `S1`–`S8` dev/test results will populate the tables below once verified prices/params are entered in `configs/levels.yaml`, budget caps are set in `configs/experiments.yaml`, Spider/BIRD raw datasets are downloaded, and the frozen test run is executed once with `--final`.

---

## 1. Run Provenance Metadata

| Field | Value |
|---|---|
| Status | Offline harness & custom held-out verified; live API runs pending |
| Experiment config | `configs/experiments.yaml` (`sql-cascade-v1`, `seed: 1234`) |
| Config hash | *Populated automatically in `results/<run_id>/manifest.json` on run* |
| Git commit | *Populated automatically in `results/<run_id>/manifest.json` on run* |
| `price_as_of` | `TODO_VERIFY` in `configs/levels.yaml` (real executors refuse to run until filled) |
| Datasets | Spider dev (pending download), BIRD dev (pending download), Custom held-out (`108` tasks built & verified) |

---

## 2. Offline Verification Evidence (Measured Today)

Before spending any API budget, every component in the pipeline was verified offline (`uv run pytest -v`):

1. **Custom Held-Out Benchmark (`src/aec/data/custom_heldout.py`)**:
   - **Schema**: New 8-table logistics/fulfillment SQLite database (`warehouses`, `suppliers`, `products`, `inventory`, `customers`, `orders`, `order_items`, `shipments`) designed from scratch for contamination control.
   - **Size & Stratification**: **108 tasks** (`27 easy`, `27 medium`, `27 hard`, `27 extra`), covering filters, joins, `GROUP BY`/`HAVING`, `EXCEPT`/`INTERSECT`, correlated subqueries, multi-CTE pipelines, and window functions (`ROW_NUMBER`, `RANK`, `DENSE_RANK`, `LAG`, moving averages).
   - **Verification**: Every gold SQL query (`108/108`) executed cleanly in the read-only SQLite sandbox (`mode=ro`), returned non-empty results, and passed both `SqlOracleVerifier` and `SqlDeployableVerifier`.
2. **End-to-End Harness & Zero-API-Call Report Regeneration**:
   - All 9 strategy configurations (`S1`, `S2`, `S3`, `S4`, `S5`, `S5b`, `S6`, `S7`, `S8`) executed in one command (`aec run --strategy all`) over 50 dev tasks with `MockExecutor`, shared `ResponseCache`, and crash-resume verification.
   - `aec freeze` + `--split test --final` guard verified against config-hash mismatch and missing `--final` flag.
   - `aec report` regenerated `summary.md` (with 95% bootstrap CIs, wasted spend, escalation funnel, and per-difficulty table) and `pareto.png` with a monkeypatched guard proving **zero executor construction / zero API calls**.

---

## 3. Primary Metrics Table (Frozen Test Split — Pending Live Run)

Generated automatically by `uv run aec report --run-id <final-run-id>` from `results/<final-run-id>/traces.db` (`10,000` bootstrap resamples, `seed: 1234`):

| Strategy | Policy / Verifier | Tasks | Accuracy (%) [95% CI] | Mean Cost ($) [95% CI] | Wasted Spend ($) [95% CI] | p95 Latency (ms) [95% CI] | Escalation Rate (%) [95% CI] |
|---|---|---:|---:|---:|---:|---:|---:|
| `S1` | Fixed `L0` (`P0`, none) | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* |
| `S2` | Fixed `L3` (`P0`, none) | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* |
| `S3` | Static Router (`P1`, none) | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* |
| `S4` | Cascade (`P2`, oracle) | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* |
| `S5` | Self-Escalate (`P3`, oracle) | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* |
| `S5b` | Self-Escalate (`P3b`, none) | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* |
| `S6` | Scaffold (`P4`, oracle) | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* |
| `S7` | Cascade Skip-L1 (`P2b`, oracle) | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* |
| `S8` | Cascade (`P2`, deployable) | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* | *Pending* |

### Pareto Plot (Cost vs. Accuracy)
Generated at `results/<final-run-id>/pareto.png` by `aec report`. Embed once live test run completes.

---

## 4. Non-Inferiority & Hypothesis Verdicts (`H1`–`H5`)

All criteria follow the pre-registered rules in [EVAL_PLAN.md](../EVAL_PLAN.md):

| ID | Hypothesis | Statistical Test | Threshold | Measured Result | Verdict |
|---|---|---|---|---|---|
| **H1** | Cascade (`S4`) meets `SC1` (non-inferior) & `SC2` (≥40% cost reduction) vs. `S2` | One-sided 95% paired bootstrap (`d = acc(S4) - acc(S2)`); two-sided 95% paired bootstrap (`1 - cost(S4)/cost(S2)`) | `CI_low(d) > -0.02` AND `CI_low(red) >= 0.40` | *Pending live run* | **Pending** |
| **H2** | Raising effort on same model before switching (`S4`) beats skipping `L1` (`S7`) | Exact McNemar + paired bootstrap cost diff (Holm-adjusted) | `S4` lower cost at non-inferior accuracy vs. `S7` | *Pending live run* | **Pending** |
| **H3** | Self-escalation without verifier (`S5b`) does not beat static router (`S3`) | Paired bootstrap accuracy-per-cost diff (Holm-adjusted) | CI includes `0` or favors `S3` | *Pending live run* | **Pending** |
| **H4** | Verbalized confidence is a weak predictor of error | Exact Mann-Whitney U AUROC (`compute_auroc`) | Confirmed if `AUROC < 0.65`; refuted if `AUROC >= 0.75` | *Pending live run* | **Pending** |
| **H5** | Share of tasks solved at `L0` decreases with difficulty rank | Spearman rank correlation (`spearman_correlation`) | Significantly negative (`rho < 0, p < 0.05`) | *Pending live run* | **Pending** |

---

## 5. Oracle vs. Deployable Gap (`S4` vs. `S8`), Per-Difficulty Breakdown, and Ablations

- **Oracle vs. Deployable Gap (`S4` vs. `S8`)**: `S4` measures the theoretical ceiling when escalation is triggered by exact execution match against `gold_sql`. `S8` measures production-feasible performance using `SqlDeployableVerifier` (syntax + read-only execution + non-empty + self-consistency). Both are always scored by the oracle. Compare their accuracy gap, escalation precision/recall, and wasted spend separately on public (`Spider + BIRD`) vs. `custom_heldout`.
- **Per-Difficulty Breakdown (`easy` / `medium` / `hard` / `extra`)**: Generated automatically by `aec report --data-dir data/processed` into `summary.md`. Report public datasets and `custom_heldout` separately to detect benchmark contamination.
- **Dev-Only Ablations** (`EVAL_PLAN.md` section 7):
  1. `max_escalations` ∈ `{1, 2, 3}`
  2. `best_of_n` ∈ `{1, 3, 5}` (`P4` / `S6`)
  3. Verifier feedback block in retry/escalation context: `on` vs. `off`
  4. `SqlDeployableVerifier` self-consistency: `enabled` (`k=3`) vs. `disabled` (`k=1`)

---

## 6. Failure Analysis Protocol

Once live traces are collected in `results/<run_id>/traces.db`, classify failing/escalating tasks via SQL over `attempts`:
1. **Escalated & recovered**: Tasks failing `L0` (`parse_error`, `exec_error`, `mismatch`) that pass at `L1`/`L2`/`L3` — measures where compute actually helps.
2. **Escalated & failed at top level (`L3`)**: Ambiguous questions, subtle schema conventions, or SQLite dialect quirks where extra compute does not resolve the error.
3. **Silent deployable false positives (`S8`)**: Queries that pass `SqlDeployableVerifier` (valid, non-empty, self-consistent) yet fail `SqlOracleVerifier` — quantifies the true cost of imperfect production verification.
4. **Blocked tasks**: Missing DB/schema conditions caught before escalation (expected 0 wasted escalation spend).

---

## 7. Limitations

1. **Benchmark Contamination**: Public `Spider` and `BIRD` dev splits may appear in LLM pretraining corpora, inflating `L0` pass rates and exaggerating cascade savings. Always compare public-set metrics against the 108-task `custom_heldout` logistics benchmark built specifically for this project.
2. **Oracle vs. Deployable Gap**: `S4`–`S7` use `SqlOracleVerifier` (`gold_sql`) to isolate policy mechanics from verifier noise; production deployments can only realize `S8`-class performance unless an equivalent deterministic test suite exists.
3. **Price and Model Versioning**: Cost savings depend heavily on the price ratio between ladder tiers and prompt-cache hit rates. All findings are strictly valid only for the exact model snapshots and `price_as_of` dates recorded in `manifest.json` and `traces.db`.
4. **Single Domain (Text-to-SQL)**: Results apply directly to executable, deterministically verifiable SQL generation and should not be extrapolated to open-ended tasks without an objective verifier.
5. **Stochasticity**: Where providers do not guarantee deterministic decoding (e.g. reasoning effort modes requiring `temperature: null`), the local response cache fixes a single realization per attempt key and bootstrap CIs capture task-sampling variance rather than multi-seed decoding variance unless `k=3` seeds are explicitly run (`EVAL_PLAN.md` section 4).

---

## 8. Reproduction Procedure (Live Run)

```bash
# 1. Verify prices and provider params in configs/levels.yaml (remove all TODO_VERIFY)
# 2. Place Spider/BIRD raw files per src/aec/data/README.md and prepare all datasets
uv run aec prepare-data

# 3. Project costs without API calls, then set max_total_usd / max_usd_per_task in configs/experiments.yaml
uv run aec estimate --config configs/experiments.yaml

# 4. Run dev baselines (S1, S2) and verify >= 5 pp accuracy spread before tuning on dev
uv run aec run --config configs/experiments.yaml --split dev --strategy S1,S2

# 5. Freeze stratified dev/test splits + config hash into data/splits.json
uv run aec freeze --config configs/experiments.yaml

# 6. Execute frozen test split ONCE with --final across all strategies
uv run aec run --config configs/experiments.yaml --split test --strategy all --final --run-id final-v1

# 7. Regenerate all tables and Pareto plot from traces with zero API calls
uv run aec report --run-id final-v1 --bootstrap-resamples 10000
```
