# Evaluation Design and Statistical Rigor

Claiming "our cascade saves 50% cost with the same accuracy" without proper sizing, paired testing, and contamination control is statistically meaningless. Follow this checklist before trusting any cascade result.

---

## 1. Dataset Sizing and Statistical Power

For paired accuracy differences `d = acc(S4) - acc(S2)` on identical tasks, variance is governed by the discordant task rate `disc = (b + c) / n` (tasks where exactly one of the two strategies succeeds):

`SE(d) ≈ sqrt(disc / n)`

Required sample size for a one-sided non-inferiority test (`alpha = 0.05`, `z_alpha = 1.645`, `power = 0.80`, `z_beta = 0.842`):

`n ≈ disc * (z_alpha + z_beta)^2 / margin^2`

Choose `margin` from the business cost of an error rather than arbitrarily fixing `2 pp`:
- **`disc = 5%`, `margin = 2 pp`, 80% power:** `n ≈ 770` (`n = 500` gives only ~64% power).
- **`disc = 10%`, `margin = 2 pp`, 80% power:** `n ≈ 1,550`.
- **`n = 100`:** Typical SE is 2–5 pp (95% CI width ±4–10 pp) — **severely underpowered** for a 2 pp margin; refuse non-inferiority claims and warn the user.
- **Stochastic decoding:** When temperature > 0 or reasoning models are non-deterministic, run `k >= 3` seeds per task and cluster bootstrap resamples by `task_id`.

### Lightweight Online Rollout (When Large Labeled Evals Are Infeasible)
If labeling `n >= 500–1,500` tasks upfront is not feasible:
1. **Shadow mode:** Log `L0` + verifier decisions alongside the existing production model without serving `L0` to users; verify break-even `p0 > (c0 + v) / c3`, false-pass rate, harmful flip rate, and `cache_read` hit rate on sampled audits.
2. **Canary + drift monitoring:** Shift 5–10% of traffic with automated rollback triggers on `p95` latency, downstream error rate, and **escalation/fallback rate** (a leading drift indicator that spikes before user complaints when `L0` or the verifier degrades).

---

## 2. Paired Tests Over Identical Tasks

Always evaluate all strategies (`S1`–`S8`) on the **exact same task set** and use paired tests (which cancel out task-difficulty variance):

1. **Primary Hypothesis (`H1`) — Pre-Registered (No Multiple-Comparison Penalty)**:
   - **Accuracy non-inferiority (`SC1`)**: Paired bootstrap (`n_resamples = 10,000`, fixed seed) of $d = \text{acc}(S4) - \text{acc}(S2)$. Non-inferior iff the **one-sided 95% lower bound** (5th percentile of bootstrap replicates) is strictly greater than $-\text{margin}$ (e.g. $> -0.02$).
   - **Cost reduction (`SC2`)**: Paired bootstrap of $R = 1 - \overline{\text{cost}}(S4) / \overline{\text{cost}}(S2)$ (including `verifier_cost_usd`). Claim "at least 40% reduction" only when the **lower bound of the two-sided 95% CI** is $\ge 0.40$; otherwise report the point estimate and CI without making the threshold claim.
2. **Exploratory Pairwise Comparisons (`H2`, `H3`, ablations)**:
   - **Accuracy**: Exact two-sided **McNemar test** (`binomtest(min(b, c), b + c, 0.5)`) on discordant task pairs.
   - **Cost & Latency**: Paired percentile bootstrap (`paired_bootstrap_diff`) for mean cost and p95/p99 latency differences (including `verifier_latency_ms`).
   - **Multiplicity control**: Adjust all exploratory pairwise p-values with **Holm-Bonferroni** (`holm_correction`) and label them exploratory.
3. **Auxiliary Diagnostics & Risk Controls**:
   - **Harmful flip rate**: Fraction of tasks where `L0` was `oracle_correct=True` but a noisy verifier escalated and the final output became `oracle_correct=False`. Score final accuracy on the **final** attempt, never `any(attempt.oracle_correct)`.
   - **Cache health**: Verify `cache_read > 0` on repeated-prefix tiers after every model/effort change.
   - **Decision thresholds**: Calibrate continuous router/verifier cutoffs on `dev` with **conformal risk control** (bounding false-pass risk at a target alpha) rather than fixed ad-hoc thresholds.
   - **Confidence calibration (`H4`)**: Exact Mann-Whitney U AUROC (`compute_auroc`) with average-rank tie handling.
   - **Difficulty monotonicity (`H5`)**: Spearman rank correlation (`spearman_correlation`) between difficulty rank and `L0` pass rate.

---

## 3. Preventing Data Leakage and Overfitting

1. **Strict `dev` vs. frozen `test` split**:
   - Tune static router rules, `max_escalations`, `best_of_n`, `require_non_empty`, and self-consistency `k` strictly on `dev`.
   - Before touching `test`, run `aec freeze` to record the stratified task IDs and `config_hash = sha256(experiment, levels, policies)` in `data/splits.json`.
   - Enforce in code that `--split test` fails unless `--final` is passed **and** `config_hash` matches the frozen hash. Run `test` **once**.
2. **Verify ladder separation on `dev` first**:
   - Before running all strategies, run `S1` (`L0`) and `S2` (`L3`) on `dev`. If `acc(L3) - acc(L0) < 5 pp`, the benchmark is too easy or saturated — add harder subsets before continuing.
3. **Contamination control**:
   - Public benchmarks (Spider, BIRD) may appear in model training sets, inflating `L0` solve rates and artificially making cascades look better than they are in production.
   - Always include an unseen **custom held-out set** (100+ tasks on a brand-new schema) and report its metrics separately alongside public benchmarks.
4. **Honesty & Provenance**:
   - Record `config_hash`, `git_commit`, `seed`, `price_as_of`, and model IDs in `manifest.json` and `traces.db`.
   - Every hypothesis must be reported as **confirmed**, **refuted**, or **inconclusive** with CIs. A negative or inconclusive result is a valid, publishable outcome.
