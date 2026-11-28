---
name: escalation-cascade
description: Use when designing or tuning an LLM agent that should raise or lower model effort, switch to a stronger model, or retry with more compute when a task is too hard; also when asked to reduce agent cost, route between models, add reasoning-effort escalation, or evaluate cost/quality tradeoffs of model routing. Enforces verifier-first design and statistically sound evaluation.
---

# Escalation cascade

Procedure for adding effort/model escalation to an agent. Follow in order. Do not skip gates.

## Gate 1: verifier exists
Escalation requires an objective failure signal (tests, schema validation, execution result, deterministic checker). If none exists, do not implement escalation. Propose building the verifier first. Model self-reported confidence is not a verifier; use it only as a logged auxiliary signal.

## Gate 2: failure is fixable by compute
If failures come from missing data, missing tools, or ambiguous requirements, more effort does not help. Classify these as `blocked` and do not escalate.

## Procedure
1. Record the baseline: current model, effort, cost per task, quality, latency.
2. Define 3-4 ladder levels (small/low effort, small/higher effort, mid model, strongest). Keep model ids, effort params, and prices in config only. Verify parameter names and prices in current provider docs.
3. Add tracing before changing behavior: per attempt record level, tokens (in/out/thinking/cache), cost, latency, verifier result, escalation reason.
4. Implement the cascade: attempt -> verify -> on failure next level, passing the previous output and verifier error text. Keep the system prompt identical per model to preserve prompt caching.
5. Add a budget controller (per-task USD, wall time, escalation count, attempts). Enforce before every call. Stop at the top level on failure; do not loop.
6. Build an eval set before judging results: at least 500 tasks for a 2 pp non-inferiority claim (n=300 gives roughly 2-2.5 pp standard error). Stratify by difficulty. Separate dev (tuning) from frozen test (one use).
7. Compare at least: always-cheap, always-strongest, static router, cascade. Score quality with the oracle even when the cascade is driven by a deployable verifier.
8. Decide from data: adopt the cascade only if quality is non-inferior (pre-set margin, paired test) and cost reduction meets the target. Report confidence intervals. If not met, report that and keep the simpler setup.

## Pitfalls
- Escalating without a verifier raises cost without raising quality.
- Cascades raise tail latency; report p95/p99.
- Switching model breaks prompt cache; account for re-paid input tokens.
- Savings exist only if a large share of tasks are solved at low levels.
- Public benchmarks may be contaminated; add a held-out custom set.

## Pointers
Reference implementation, harness, and measured results: this repository (`src/aec`, `docs/RESULTS.md`). Read `references/` for signals, policies, verifier patterns, and eval design once they exist.
