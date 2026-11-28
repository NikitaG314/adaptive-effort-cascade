# Escalation Policies (`P0`–`P4`, `P2b`)

All policies operate inside the same bounded solve loop (`Router -> BudgetController.authorize -> Cache/Executor -> Verifier -> TraceLogger -> EscalationPolicy.next`). They differ only in how they react to failures.

## Policy Comparison Matrix

| Policy | Strategy IDs | Ladder / Mechanism | Best When | Cost / Latency / Cache Tradeoffs |
|---|---|---|---|---|
| **P0 Fixed** | `S1` (`L0`), `S2` (`L3`) | Single attempt at one fixed level; never escalates. | Baselines, or when `L0` accuracy is already within margin or `L0` fails so often that cascading wastes money. | Zero wasted spend, predictable p95 latency, simplest ops. Overpays (`S2`) or underperforms (`S1`). |
| **P1 StaticRoute** | `S3` | Rule-based `StaticRouter` estimates task difficulty upfront (`easy -> L0`, `medium -> L1`, `hard -> L2`, `extra -> L3`); single attempt, no escalation. | Objective verifier is unavailable or too slow, yet task complexity has strong observable upfront cues (table count, keywords, prompt length). | Single-call latency (no multi-hop tail latency), zero wasted spend. Cannot recover from misrouted tasks. Thresholds must be tuned on `dev` only. |
| **P2 Cascade** | `S4` (oracle), `S8` (deployable) | Starts at `L0`; on verifier failure, escalates `L0 -> L1 -> L2 -> L3` with verifier error feedback. | Default starting policy whenever an objective verifier exists and a large share of tasks pass at `L0`/`L1`. | Raises effort on the same model (`L0 -> L1`) before switching models (`L1 -> L2`), preserving provider prompt cache across `L0 -> L1`. Higher p95/p99 latency on hard tasks; wasted spend on failed lower steps. |
| **P2b Cascade-skip** | `S7` | Same as `P2`, configured with `ladder: [L0, L2, L3]` (skips `L1`). | Testing `H2`: whether raising reasoning effort on a small model (`L1`) actually beats jumping straight to a stronger model (`L2`). | Saves one latency hop when `L1` rarely rescues `L0` failures, but breaks prompt cache earlier by switching models immediately. |
| **P3 / P3b SelfEscalate** | `S5` (with verifier), `S5b` (tool-only) | Exposes an `escalate(reason, required_level)` tool. `P3` combines tool + verifier; `P3b` relies on tool alone. | Research control (`H3`) or logging model uncertainty alongside a hard verifier (`P3`). **Never ship `P3b` to production.** | `P3b` is vulnerable to both under-escalation (confident errors) and over-escalation (unnecessary spend). |
| **P4 CascadeScaffold** | `S6` | At each level: `retries_with_feedback` same-level retry → `best_of_n` same-level sampling → only then escalate to next tier. | Strong verifier with high error-recovery from feedback (e.g. compiler/SQL error messages) and huge price gap between `L0`/`L1` and `L2`/`L3`. | Maximizes prompt-cache reuse and keeps spend on cheap tiers, but increases attempt count and tail latency (`p95`/`p99`) significantly on hard tasks. |

## Mandatory Stop Rules (Every Policy)

1. **Verifier passed** → stop immediately (`final_status="passed"`).
2. **Blocked failure (Gate 2)** → missing database, empty schema, or missing tool → stop immediately (`final_status="blocked"`, zero escalations).
3. **Budget denied** → `BudgetController.authorize` returns `False` on `max_usd_per_task`, `max_total_usd`, `max_attempts_per_task`, `max_escalations`, or `max_wall_seconds_per_task` → stop immediately (`final_status="budget_exceeded"`).
4. **Escalation cap or top of ladder reached** → stop (`final_status="failed"`). Never loop indefinitely at `L3`.

## Prompt Caching & Context Passing Rule

When retrying (`P4`) or escalating (`P2`/`P2b`/`P3`), keep the **system prompt byte-identical** and append the previous attempt plus `VerifierResult.detail` inside the user/feedback block. This maximizes `cache_read` hits on same-model transitions (`L0 -> L1` and same-level retries/best-of-N) while giving the next attempt concrete diagnostic evidence.

*Measured tradeoffs note: Populate observed `S1`–`S8` cost/accuracy/p95 ratios from `docs/RESULTS.md` once the frozen live test run completes.*
