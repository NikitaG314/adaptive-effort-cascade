# Adaptive Effort Cascade (`aec`) — Evaluation Results

> **Execution Status: COMPLETE — Live Frozen Test Run (`klio-heldout-test`) Verified.**
> All 9 strategies (`S1`–`S8`) were executed end-to-end on the `dev` split (`n=32`) and once on the frozen `test` split (`n=76`, `--final`) using the 108-task `custom_heldout` logistics SQLite benchmark via Klio (`https://api.klio.tech/v1`). Total frozen test spend across all 9 strategies was **\$0.8353**. All tables below are generated directly from `results/klio-heldout-test/traces.db` via `uv run aec report --run-id klio-heldout-test` (zero API calls).

---

## 1. Run Provenance Metadata

| Field | Value |
|---|---|
| Run ID | `klio-heldout-test` (`--split test --final`) |
| Experiment config | `configs/experiments.yaml` (`sql-cascade-v1`, `seed: 1234`) |
| Config hash | `4f7a664e5136b88b34348415a7bd0c2d613d5e44fee28aba3f903c8873f8c863` |
| Split hash | `9e3eb658d7a94128d5367b9c18cd0f361f3adb09e9c9bb3dcfd112d033f8b49b` |
| Git commit | `0c3f811` |
| `price_as_of` | `2026-11-29` (`L0`/`L1`: `zai-org/GLM-5.3-Flash` \$0.15/\$0.50 per MTok; `L2`/`L3`: `deepseek/deepseek-v4.1-flash-1017` \$0.15/\$0.60 per MTok) |
| Dataset | `custom_heldout` (`108` tasks total: `32 dev`, `76 test` stratified across `easy`/`medium`/`hard`/`extra`) |

---

## 2. Primary Metrics Table (Frozen Test Split, `n=76`, 95% Bootstrap CI)

| Strategy | Policy / Verifier | Tasks | Accuracy (%) [95% CI] | Mean Cost (\$) [95% CI] | Wasted Spend (\$) [95% CI] | p95 Latency (ms) [95% CI] | Escalation Rate (%) [95% CI] |
|---|---|---:|---:|---:|---:|---:|---:|
| `S1` | Fixed `L0` (`P0`, none) | 76 | 55.3 [44.7, 67.1] | 0.000121 [0.000112, 0.000131] | 0.000000 [0.000000, 0.000000] | 1515.2 [1225.5, 2280.0] | 0.0 [0.0, 0.0] |
| `S2` | Fixed `L3` (`P0`, none) | 76 | 63.2 [52.6, 73.7] | 0.000294 [0.000249, 0.000343] | 0.000000 [0.000000, 0.000000] | 4058.5 [3726.8, 4844.0] | 0.0 [0.0, 0.0] |
| `S3` | Static Router (`P1`, none) | 76 | 63.2 [52.6, 73.7] | 0.000305 [0.000253, 0.000364] | 0.000000 [0.000000, 0.000000] | 4186.2 [3281.2, 5219.0] | 0.0 [0.0, 0.0] |
| `S4` | Cascade (`P2`, oracle) | 76 | **81.6 [72.4, 89.5]** | 0.001490 [0.000976, 0.002062] | 0.000694 [0.000414, 0.001020] | 47919.5 [33214.8, 107079.0] | 44.7 [32.9, 55.3] |
| `S5` | Self-Escalate (`P3`, oracle) | 76 | 68.4 [57.9, 78.9] | 0.001310 [0.000840, 0.001856] | 0.000757 [0.000443, 0.001152] | 32675.2 [18095.8, 88452.0] | 44.7 [32.9, 55.3] |
| `S5b` | Self-Escalate (`P3b`, none) | 76 | 55.3 [44.7, 67.1] | 0.000148 [0.000139, 0.000157] | 0.000000 [0.000000, 0.000000] | 1207.0 [1097.5, 1421.0] | 0.0 [0.0, 0.0] |
| `S6` | Scaffold (`P4`, oracle) | 76 | **93.4 [86.8, 98.7]** | 0.005507 [0.003341, 0.007853] | 0.004506 [0.002665, 0.006507] | 237093.8 [164313.0, 312787.0] | 30.3 [19.7, 40.8] |
| `S7` | Cascade Skip-`L1` (`P2b`, oracle) | 76 | 75.0 [65.8, 84.2] | 0.001318 [0.000875, 0.001815] | 0.000418 [0.000259, 0.000595] | 55424.5 [32334.8, 68216.0] | 44.7 [32.9, 55.3] |
| `S8` | Cascade (`P2`, deployable) | 76 | 59.2 [48.7, 69.7] | 0.000499 [0.000363, 0.000687] | 0.000348 [0.000243, 0.000490] | 5759.2 [4271.8, 25434.0] | 9.2 [2.6, 15.8] |

### Extended Latency, Tail Cost & Escalation Precision/Recall

| Strategy | p95 Cost (\$) | p50 Latency (ms) | p99 Latency (ms) | Esc. Precision (%) | Esc. Recall (%) |
|---|---:|---:|---:|---:|---:|
| `S1` | 0.000202 | 796.0 | 2299.8 | N/A | 0.0% |
| `S2` | 0.000765 | 1312.0 | 5793.0 | N/A | 0.0% |
| `S3` | 0.000779 | 1350.5 | 6043.2 | N/A | 0.0% |
| `S4` | 0.006423 | 1147.5 | 108125.5 | 100.0% | 100.0% |
| `S5` | 0.004931 | 1030.5 | 93343.0 | 100.0% | 100.0% |
| `S5b` | 0.000225 | 875.0 | 1432.5 | N/A | 0.0% |
| `S6` | 0.028795 | 1147.5 | 331929.8 | 100.0% | 67.6% |
| `S7` | 0.005420 | 1147.5 | 82939.2 | 100.0% | 100.0% |
| `S8` | 0.000847 | 2763.5 | 26441.5 | 100.0% | 20.6% |

### Pareto Plot (Cost vs. Accuracy)

![Pareto Plot](klio-heldout-test-pareto.png)

Generated from `traces.db` by `uv run aec report --run-id klio-heldout-test`.

---

## 3. Non-Inferiority & Hypothesis Verdicts (`H1`–`H5`)

All criteria follow the pre-registered statistical rules (`SC1` non-inferiority within 2 pp, `SC2` ≥40% cost reduction, Holm-Bonferroni for exploratory comparisons):

| ID | Hypothesis | Measured Result | Verdict |
|---|---|---|---|
| **H1** | Cascade (`S4`) meets `SC1` (non-inferior within 2 pp) & `SC2` (≥40% cost reduction) vs. `S2` | `d=+18.4 pp` (95% lower `+11.8 pp` — `SC1` passed), `cost_red=-406.5% [-556.8%, -261.5%]` (`SC2` failed) | **Refuted** |
| **H2** | Raising effort on same model before switching (`S4`) beats skipping `L1` (`S7`) | `acc_diff=+6.6 pp`, `cost_diff=$+0.000172` (CI_high `$+0.000517`), Holm `p=0.125` | **Inconclusive** |
| **H3** | Self-escalation without verifier (`S5b`) does not beat static router (`S3`) | `acc_diff=-7.9 pp [-14.5, -2.6]`, Holm `p=0.062` (`S5b` triggered 0.0% escalations) | **Confirmed** |
| **H4** | Verbalized confidence is a weak predictor of error (`AUROC < 0.65`) | `AUROC=0.757` (`n=677` attempts) | **Refuted** |
| **H5** | Share of tasks solved at `L0` decreases with difficulty rank | `Spearman rho=-0.686`, `p=0.0000` | **Confirmed** |

---

## 4. Escalation Funnel & Per-Difficulty Breakdown

### Escalation Funnel (Final Level Share, `n=76`)

| Strategy | L0 | L1 | L2 | L3 |
|---|---:|---:|---:|---:|
| `S1` | 76 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) |
| `S2` | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 76 (100.0%) |
| `S3` | 0 (0.0%) | 0 (0.0%) | 75 (98.7%) | 1 (1.3%) |
| `S4` | 42 (55.3%) | 7 (9.2%) | 9 (11.8%) | 18 (23.7%) |
| `S5` | 42 (55.3%) | 6 (7.9%) | 3 (3.9%) | 25 (32.9%) |
| `S5b` | 76 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) |
| `S6` | 53 (69.7%) | 4 (5.3%) | 12 (15.8%) | 7 (9.2%) |
| `S7` | 42 (55.3%) | 0 (0.0%) | 10 (13.2%) | 24 (31.6%) |
| `S8` | 69 (90.8%) | 5 (6.6%) | 2 (2.6%) | 0 (0.0%) |

### Key Per-Difficulty Accuracy (`19` tasks per tier)

| Strategy | `easy` (19) | `medium` (19) | `hard` (19) | `extra` (19) |
|---|---:|---:|---:|---:|
| `S1` (`L0` fixed) | 89.5% | 84.2% | 47.4% | 0.0% |
| `S2` (`L3` fixed) | 94.7% | 89.5% | 57.9% | 10.5% |
| `S4` (Cascade oracle) | **100.0%** | **94.7%** | **89.5%** | **42.1%** |
| `S6` (Scaffold oracle) | **100.0%** | **100.0%** | **100.0%** | **73.7%** |
| `S7` (Skip-`L1` oracle) | 100.0% | 94.7% | 78.9% | 26.3% |
| `S8` (Cascade deployable) | 94.7% | 89.5% | 47.4% | 5.3% |

---

## 5. Failure Analysis & Key Findings (`results/klio-heldout-test/traces.db`)

1. **Verifier-Guided Escalation Outperforms Single-Shot Frontier Models (`+18.4` to `+30.2 pp`)**:
   - `S4` recovered **20 tasks** that failed at `L0` (`81.6%` vs `S2` `63.2%`), while `S6` (`retry + best_of_n`) reached **93.4%** (`100%` on `easy`, `medium`, and `hard`).
   - Only **14 tasks** in `S4` failed after reaching `L3` (primarily multi-CTE / window-function `extra` queries).
2. **Why `H1` Cost Reduction (`SC2`) Was Refuted (`-406.5%`)**:
   - `L0` (`GLM-5.3-Flash`, `$0.15/$0.50`) and `L3` (`DeepSeek V4.1 Flash`, `$0.15/$0.60`) differ by only `1.2×` in output token price. When `44.7%` of tasks escalate through 2–4 tiers with reasoning tokens, total token spend exceeds a single `L3` call—even though median latency stays faster (`1147.5 ms` vs `1312.0 ms`). Real cost reduction requires a steeper tier price ratio (e.g., `10×–30×` between `L0` and `L3`).
3. **Oracle vs. Deployable Gap (`S4` `81.6%` vs `S8` `59.2%`)**:
   - `S8` achieved `100%` escalation precision (`0` wasted escalations on valid queries) but only `20.6%` recall: **31 tasks** produced syntactically valid, non-empty, self-consistent (`k=3`) SQL at `L0` that nonetheless failed `SqlOracleVerifier` (silent logical false positives such as wrong `JOIN` or missing `HAVING` filter).
4. **Self-Escalation Without a Verifier Fails (`S5b`: `55.3%`, `0.0%` Escalations)**:
   - `S5b` never invoked the `escalate` tool (`0/76`), confirming `H3` (`-7.9 pp` behind `S3`).
5. **Note on `H4` (`AUROC = 0.757`)**:
   - On `klio-heldout-test` (`n=677`), verbalized confidence achieved `AUROC=0.757` (refuting `AUROC < 0.65`), whereas on `dev` runs (`openai-heldout-dev` `0.619`, `klio-heldout-dev` `0.719`) calibration was weaker. Even at `0.757`, confidence alone does not tell *which* SQL bug occurred, so external execution feedback remains essential.

---

## 6. Limitations

1. **Single Benchmark (`custom_heldout`)**: Public `Spider` and `BIRD` dev splits were not downloaded; all live numbers measure the uncontaminated 108-task `custom_heldout` logistics schema (`32 dev`, `76 test`).
2. **Narrow Price Ratio (`1.2×`)**: On Klio, `GLM-5.3-Flash` and `DeepSeek V4.1 Flash` have nearly equal per-token prices, which isolates accuracy/latency gains from cascade feedback but prevents `SC2` (`≥40%` cost reduction).
3. **Oracle vs. Deployable Gap**: `S4`–`S7` rely on `SqlOracleVerifier` (`gold_sql`); production deployments without ground-truth test suites achieve `S8`-class performance unless stronger semantic/schema verifiers are added.
4. **Price and Model Versioning**: All findings apply strictly to `GLM-5.3-Flash` and `deepseek-v4.1-flash-1017` at `price_as_of: 2026-11-29` recorded in `manifest.json`.
