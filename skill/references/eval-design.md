# Evaluation Design and Statistical Rigor

Claiming "our cascade saves 50% cost with the same accuracy" without proper sizing, paired testing, and contamination control is statistically meaningless. Follow this checklist before trusting any cascade result.

---

## 1. Dataset Sizing and Statistical Power

For binary accuracy around $p \approx 0.70\text{–}0.85$, the standard error of a single accuracy estimate is $\sqrt{p(1-p)/n}$, and the standard error of a paired difference $d = \text{acc}(S4) - \text{acc}(S2)$ depends on the discordant rate $p_{\text{disc}} = (b + c)/n$:

$$\text{SE}(d) \approx \sqrt{\frac{p_{\text{disc}}}{n}}$$

- **$n = 100$**: Typical SE of an accuracy difference is **3–5 pp** (95% CI width $\pm 6\text{–}10$ pp). **Completely underpowered** for a 2 pp non-inferiority margin — warn the user immediately and refuse to draw non-inferiority conclusions from $n = 100$.
- **$n = 300$**: Typical SE is still **2–2.5 pp**; a true 0 pp difference will routinely fail a 2 pp non-inferiority bound purely from sampling noise.
- **$n \ge 500$** (stratified across difficulty): Minimum recommended frozen test size to resolve a **2 pp** non-inferiority margin reliably.

---

## 2. Paired Tests Over Identical Tasks

Always evaluate all strategies (`S1`–`S8`) on the **exact same task set** and use paired tests (which cancel out task-difficulty variance):

1. **Primary Hypothesis (`H1`) — Pre-Registered (No Multiple-Comparison Penalty)**:
   - **Accuracy non-inferiority (`SC1`)**: Paired bootstrap (`n_resamples = 10,000`, fixed seed) of $d = \text{acc}(S4) - \text{acc}(S2)$. Non-inferior iff the **one-sided 95% lower bound** (5th percentile of bootstrap replicates) is strictly greater than $-\text{margin}$ (e.g. $> -0.02$).
   - **Cost reduction (`SC2`)**: Paired bootstrap of $R = 1 - \overline{\text{cost}}(S4) / \overline{\text{cost}}(S2)$. Claim "at least 40% reduction" only when the **lower bound of the two-sided 95% CI** is $\ge 0.40$; otherwise report the point estimate and CI without making the threshold claim.
2. **Exploratory Pairwise Comparisons (`H2`, `H3`, ablations)**:
   - **Accuracy**: Exact two-sided **McNemar test** (`binomtest(min(b, c), b + c, 0.5)`) on discordant task pairs.
   - **Cost & Latency**: Paired percentile bootstrap (`paired_bootstrap_diff`) for mean cost and p95/p99 latency differences.
   - **Multiplicity control**: Adjust all exploratory pairwise p-values with **Holm-Bonferroni** (`holm_correction`) and label them exploratory.
3. **Auxiliary Diagnostics**:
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
