---
name: escalation-cascade
description: Use when designing or tuning an LLM agent that should raise or lower model effort, switch to a stronger model, or retry with more compute when a task is too hard; also when asked to reduce agent cost, route between models, add reasoning-effort escalation, or evaluate cost/quality tradeoffs of model routing. Enforces verifier-first design and statistically sound evaluation.
---

# Escalation Cascade

Procedure for adding effort/model escalation to an LLM agent. Follow the gates and steps in order. Do not skip gates.

## Gate 1: Objective verifier exists
Escalation requires an objective failure signal (unit tests, schema/invariant validation, read-only execution result, deterministic checker).
- **If no objective verifier exists**, refuse to implement escalation and propose building a verifier first (see [references/verifiers.md](references/verifiers.md)).
- **Model self-reported confidence is NOT a verifier.** Push back on requests to escalate solely from verbalized confidence or unverified self-escalation tools; log confidence only as an auxiliary calibration signal (see [references/signals.md](references/signals.md)).

## Gate 2: Failure is fixable by compute
If failures stem from missing data, missing tools, missing permissions, or ambiguous requirements, higher effort and stronger models cannot fix them. Classify these failures as `blocked` and stop immediately with **zero escalations**.

## Procedure
1. **Record the baseline**: Measure current model, effort, mean/p95 cost per task, accuracy (via oracle), and p50/p95/p99 latency.
2. **Define a 3–4 level ladder in config only**: `L0` (cheap model / minimal effort), `L1` (same cheap model / raised effort), `L2` (mid model / medium effort), `L3` (strongest model / high effort). Keep model IDs, providers, opaque `request_params`, and per-MTok prices out of code. Verify parameter names and pricing against current official provider docs before running real APIs.
3. **Add tracing before changing behavior**: Log every attempt before the next step starts (`level_id`, `model`, `tokens_in/out/thinking`, `cache_read/write`, `cost_usd`, `latency_ms`, `verifier_signal`, `action`, `escalation_reason`, `cache_hit`).
4. **Implement the cascade**: `route -> authorize_budget -> run -> verify -> log -> next_action`. Pass the previous output and safe `VerifierResult.detail` into `feedback_block`, while keeping the system prompt **byte-identical** on the same model to preserve provider prompt caching (see [references/policies.md](references/policies.md)).
5. **Enforce a hard budget controller before every call**: Require `max_usd_per_task`, `max_total_usd`, `max_escalations`, `max_attempts_per_task`, and `max_wall_seconds_per_task`. Never loop past top level; terminate cleanly on budget denial or `blocked`.
6. **Size and freeze the eval set before judging**: Use $n \ge 500$ tasks for a 2 pp non-inferiority margin ($n=100$ has $\sim 4$–$5$ pp SE and cannot resolve a 2 pp margin; $n=300$ still has $\sim 2$–$2.5$ pp SE). Stratify by difficulty, tune thresholds strictly on `dev`, freeze `test` with a config hash, and add a custom held-out set to detect benchmark contamination (see [references/eval-design.md](references/eval-design.md)).
7. **Compare against real baselines**: Evaluate at least always-cheap (`S1`), always-strongest (`S2`), static router (`S3`), oracle-driven cascade (`S4`), and deployable-verifier cascade (`S8`). Always score final accuracy with the oracle and report the `S4` vs. `S8` gap.
8. **Decide strictly from confidence intervals**: Adopt the cascade only if accuracy is statistically non-inferior (one-sided 95% CI lower bound $> -\text{margin}$) and paired bootstrap cost reduction meets the target. Report negative or inconclusive results honestly.

## Pitfalls
- **Escalating without an objective verifier** raises cost and tail latency without reliably improving quality.
- **Tail latency inflates**: Multi-step escalations multiply worst-case latency; always track p95/p99 alongside mean cost.
- **Model switches break prompt cache**: Moving from `L1` to `L2` re-pays uncached input tokens; test raising effort on the same model (`L0 -> L1`) before switching models (`L0 -> L2`).
- **Low `L0` solve rate kills savings**: If too few tasks pass at `L0`, wasted spend on failed lower attempts makes the cascade more expensive than starting directly at `L2`/`L3`.
- **Contaminated public benchmarks**: Public dev splits often overstate `L0` pass rates; validate on an unseen held-out schema/task set.

## References & Verification
- Signal catalog and calibration caveats: [references/signals.md](references/signals.md)
- Policy matrix (`P0`–`P4`, `P2b`) and stop rules: [references/policies.md](references/policies.md)
- Domain verifier patterns and sandbox security: [references/verifiers.md](references/verifiers.md)
- Statistical power, non-inferiority, and contamination control: [references/eval-design.md](references/eval-design.md)
- Skill behavioral test scenarios: [tests/scenarios.md](tests/scenarios.md)
- Reference implementation & current evaluation status: `src/aec/` and `docs/RESULTS.md` *(update this skill with live measured findings once the frozen test run in `docs/RESULTS.md` completes)*.
