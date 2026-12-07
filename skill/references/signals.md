# Escalation Signals Catalog

Every escalation decision needs a trigger. Signals differ sharply in **precision** (fraction of escalations where the lower level was actually wrong) and **recall** (fraction of true lower-level errors caught before returning).

| Signal | Category | Typical Precision | Typical Recall | Safe as Standalone Trigger? | Notes & Failure Modes |
|---|---|---|---|---|---|
| **Oracle execution / unit-test failure** | Objective (offline ceiling) | Very High | High | Yes (eval upper bound / test-backed code) | Exact match against `gold_sql` or full test suite. Unavailable in production text-to-SQL; used in `S4`–`S7` to isolate policy performance from verifier noise. |
| **Syntax / parse error** (`parse_error`) | Objective (deployable) | Very High (~1.0) | Low–Medium | Yes | Rejects non-SELECT/WITH SQL, malformed JSON, or syntax errors. Catches broken outputs cheaply with near-zero false escalations, but misses semantically wrong valid queries. |
| **Runtime execution error** (`exec_error`) | Objective (deployable) | High | Medium | Yes (with Gate 2 check) | Missing column/table hallucinations by the model are compute-fixable; missing DB file or missing tool/permissions MUST be classified as `blocked`, not escalated. |
| **Execution timeout** (`timeout`) | Objective (deployable) | High | Low | Yes | Catches Cartesian joins or runaway recursive CTEs in read-only sandbox. Feed timeout warning back on escalation so the next tier simplifies the query. |
| **Empty result set** (`empty`) | Heuristic (deployable) | Medium | Low–Medium | Only when domain expects non-empty answers | High false-escalation risk if legitimate queries can return 0 rows. Make configurable (`require_non_empty`) and tune on `dev`. |
| **Self-consistency disagreement** (`inconsistent`) | Stochastic (deployable) | Medium–High | Medium | Yes (with budget accounting) | Runs `K-1` extra samples at the same level and checks execution-result agreement (`>= agreement_threshold`). **Cost trap:** extra samples multiply low-tier cost and latency, so every sample must be billed and traced. Also fails silently when the model is consistently wrong across all `K` samples. |
| **Model self-escalation tool** (`escalate_tool_called`) | Model self-report | Low–Medium | Low–Medium | **No** (auxiliary only) | In `P3` (`S5`), log as an extra signal alongside a verifier. In `P3b` (`S5b`), tested as a negative control (`H3`) expected not to outperform a zero-overhead static router (`S3`). |
| **Verbalized confidence** (`verbalized_confidence`) | Model self-report | Low–Medium | Low–Medium | **No** | Calibration varies sharply by model/dataset (`AUROC = 0.619` on `openai-heldout-dev`, `0.757` on `klio-heldout-test`), and a scalar score gives zero diagnostic error detail for retry feedback. Log for calibration analysis only; never gate production escalation on it alone. |

## Practical Signal Engineering Rules

1. **Measure escalation precision, recall, and harmful flip rate against the oracle.** A noisy deployable signal with 40% precision wastes 60% of escalation spend on already-correct `L0` answers and causes **harmful flips** (`P(final wrong | L0 correct)`).
2. **Separate signal from decision policy.** For continuous signals (reward-model scores, self-consistency agreement, router probabilities), calibrate thresholds on `dev` using **conformal risk control** or expected-utility optimization to bound false-pass and latency SLA risks — never hardcode arbitrary `0.5` or `0.8` cutoffs.
3. **Never feed secrets or ground truth into `VerifierResult.detail`.** Keep feedback limited to safe execution errors, schema hints, or consistency diagnostics.
4. **Separate `blocked` from `exec_error`.** Before escalating any runtime error, check whether the missing resource is absent from the environment/schema (`blocked`) vs. invented by the model (compute-fixable).
5. **Measured reference numbers (`docs/RESULTS.md`, `klio-heldout-test`, `n=76`):**
   - `S8` deployable verifier (`parse` + `exec` + `non_empty` + `k=3` self-consistency): **100.0% precision**, **20.6% recall** — 31 syntactically valid, self-consistent `L0` queries had silent logical bugs (`S8` `59.2%` vs `S4` oracle `81.6%`).
   - `S5b` self-escalation tool alone: **0.0% escalation rate (`0/76`)**, trailing static router `S3` by `-7.9 pp`.
   - `H4` verbalized confidence: `AUROC = 0.757` (`n=677` attempts on `klio-heldout-test`; `0.619` on `openai-heldout-dev`) — refutes a universal `< 0.65` ceiling, yet still cannot supply actionable error feedback.
