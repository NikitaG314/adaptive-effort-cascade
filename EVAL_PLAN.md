# EVAL_PLAN.md

## 1. Data

| Set | Source | Use |
|---|---|---|
| Spider dev | Public dataset, difficulty labels easy/medium/hard/extra | Main |
| BIRD dev | Public dataset | Harder subset |
| Custom held-out | 100+ tasks on a new schema written by hand, with gold SQL and expected results | Contamination control |

Public datasets may be in model training data. Report custom held-out results separately and compare with public-set results.

Splits: stratified by difficulty, fixed seed. `dev` for tuning thresholds, router rules, N for best-of-N. `test` frozen via `aec freeze` (stores task ids and config hash in `data/splits.json`). Test size >= 500 tasks (combined Spider+BIRD), custom set reported on its own. Rationale: with n=300 the standard error of an accuracy difference is about 2-2.5 pp, so a 2 pp margin cannot be resolved.

## 2. Strategies

| ID | Router / Policy | Verifier driving decisions |
|---|---|---|
| S1 | Fixed L0 (P0) | none |
| S2 | Fixed L3 (P0) | none |
| S3 | Static router (P1) | none |
| S4 | Cascade (P2) | oracle |
| S5 | Cascade + self-escalation (P3) | oracle; plus variant S5b with tool call as only trigger |
| S6 | Cascade + scaffolding (P4) | oracle |
| S7 | Cascade without L1 (P2b) | oracle |
| S8 | Cascade (P2) | deployable |

Accuracy is always scored by the oracle.

## 3. Metrics

Accuracy; mean and p95 cost per task; p50/p95/p99 latency; escalation rate and distribution by level; wasted spend (cost of attempts that failed and were later escalated); escalation precision and recall (escalated vs lower level actually wrong per oracle); AUROC of verbalized confidence for error (H4); per-difficulty breakdown of all of the above.

## 4. Statistics

- 95% bootstrap CIs, 10,000 resamples over tasks, fixed seed, for every metric.
- Paired comparisons on identical tasks: McNemar exact test for accuracy; paired bootstrap for differences in cost and latency.
- Non-inferiority (SC1): estimate d = acc(S4) - acc(S2). Non-inferior if the lower bound of the one-sided 95% CI of d is greater than -0.02.
- Cost reduction (SC2): paired bootstrap of 1 - mean_cost(S4)/mean_cost(S2); require the lower CI bound >= 0.40 to claim "at least 40%". Otherwise report the point estimate and CI without the claim.
- Multiple comparisons: H1 is the pre-registered primary hypothesis (no correction). Other pairwise tests use Holm correction and are labeled exploratory.
- Stochasticity: where the provider allows seed/temperature control, run k=3 seeds for S1, S2, S4 and report the between-run variance. Otherwise the cache fixes one realization and bootstrap covers sampling variance; state this limitation.

## 5. Hypothesis decision table

| H | Confirmed if | Refuted if |
|---|---|---|
| H1 | SC1 and SC2 both satisfied | Either clearly violated (CI excludes threshold) |
| H2 | S4 dominates S7 on cost at non-inferior accuracy | S7 dominates S4 |
| H3 | S5b not better than S3 (CI of accuracy-per-cost difference includes 0 or favors S3) | S5b significantly better than S3 |
| H4 | AUROC < 0.65 | AUROC >= 0.75 |
| H5 | Spearman correlation between difficulty rank and L0 pass rate is significantly negative | Not significant |

Anything between thresholds is "inconclusive" and is reported as such.

## 6. Procedure

1. `aec prepare-data`; build splits; build custom set.
2. `aec estimate` (cost projection per strategy), confirm `max_total_usd`.
3. Run S1, S2 on dev; check that ladder levels differ meaningfully in accuracy on dev. If L0 and L3 differ by less than 5 pp overall, add harder subsets (BIRD, extra-hard) before continuing, and document it.
4. Tune router thresholds, N, `max_escalations`, deployable verifier parameters on dev only.
5. `aec freeze`: store configs hash and split.
6. Run S1-S8 on test with `--final`, once.
7. `aec report` generates RESULTS tables and Pareto plot from traces.
8. Write `docs/RESULTS.md`: results, H1-H5 verdicts, failure analysis (which task types escalate and why), limitations (contamination, oracle vs deployable gap, prices/models as of date, single domain).

## 7. Ablations (dev only, reported in RESULTS)

Max escalations (1, 2, 3); N in best-of-N (1, 3, 5); feedback in retry context on/off; deployable verifier with/without self-consistency.
