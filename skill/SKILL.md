---
name: escalation-cascade
description: Use when designing or tuning an LLM agent that should raise or lower model effort, switch to a stronger model, or retry with more compute when a task is too hard; also when asked to reduce agent cost, route between models, add reasoning-effort escalation, or evaluate cost/quality tradeoffs of model routing. Enforces verifier-first design, economic break-even checks, latency gates, and statistically sound evaluation.
---

# Escalation Cascade

Procedure for adding effort/model escalation to an LLM agent. Pass all three gates before writing cascade code. Do not skip gates.

## Gate 1: Objective verifier with measured recall
Escalation requires an external failure signal — not model self-confidence.
- **No verifier:** Refuse to implement escalation and propose building a verifier first (see [references/verifiers.md](references/verifiers.md)).
- **Partial / deployable verifiers** (syntax, schema validation, non-empty output, self-consistency): Valid syntax does not equal semantic correctness. Before letting a partial verifier drive escalation (`S8`), measure its **false-pass rate**, **error recall**, and **harmful flip rate** (`L0` correct -> final wrong) against an oracle on `dev`. Calibrate continuous scores via conformal risk control or expected utility rather than arbitrary thresholds (e.g. `0.5`/`0.8`).
- **Self-reported confidence is NOT a verifier:** Push back on escalating solely from verbalized confidence or unverified self-escalation tools; even moderate AUROC gives zero diagnostic feedback for retries. Log confidence only as an auxiliary calibration signal (see [references/signals.md](references/signals.md)).

## Gate 2: Failure is fixable by compute
Classify deterministic environment/input blockers — missing data, missing files/tables/tools, HTTP 401/403/404 permissions, empty required inputs — as `blocked` and stop immediately with **zero escalations**. Only compute-fixable errors (wrong logic, parse/runtime bugs, failing tests) may escalate. (Ambiguous requirements are a gray zone: clarify first when interactive, rather than burning compute blindly.)

## Gate 3: Latency SLO fits sequential retries
A 3–4 step sequential cascade multiplies tail latency (`p95`/`p99`). If interactive `p95` SLO cannot absorb worst-case sequential retries, cap `max_escalations=1`, use **pre-generation routing** (`S3`), or use **speculative hedging** (parallel launch with cancellation) instead of a deep sequential ladder.

## Procedure
1. **Measure baseline and check break-even:** Record current model, effort, `L0` solve rate `p0`, mean/p95 cost (`c0`, `c3`), verifier cost `v`, oracle accuracy, and `p50`/`p95`/`p99` latency (including verifier latency `v_ms`). For a cascade to save money over always-strongest `L3`, verify **`p0 > (c0 + v) / c3`** (ignoring feedback-token overhead). If `p0` fails this bound or `c3 / c0` is narrow (e.g. `< 2x`), a cascade can still lift accuracy via feedback (`+18 pp` measured), but **cannot** cut total cost.
2. **Define the ladder in config only:** Keep model IDs, providers, `base_url`/`api_key_env` overrides, opaque `request_params`, and per-MTok prices out of code so new gateways need zero code edits. Prefer **cache-preserving local test-time compute** (`L0` feedback retry / `best_of_n`) before cache-busting transitions (`L0 -> L1` effort bump or `L1 -> L2` model switch -> `L3` strongest). Verify current provider parameter names (OpenAI Responses `reasoning.effort`, Anthropic `output_config.effort` + `thinking: {type: "adaptive"}`, Gemini `thinking_config.thinking_level`) and pricing against official docs before live runs.
3. **Add tracing and cache-health checks before changing behavior:** Log every attempt before the next step starts (`level_id`, `model`, `tokens_in/out/thinking`, `cache_read/write`, `cost_usd`, `latency_ms`, `verifier_cost_usd`, `verifier_latency_ms`, `verifier_signal`, `action`, `escalation_reason`, `cache_hit`). Verify `cache_read > 0` after **every** model or effort lever change — silent cache invalidation looks like a cost regression.
4. **Implement the cascade loop:** `route -> authorize_budget -> run -> verify -> log -> next_action`. Pass prior output and **sanitized** `VerifierResult.detail` into `feedback_block` — never inject raw untrusted DB rows or external payloads into prompts (prompt-injection risk; pass structured error codes, sanitized exceptions, or schema diffs only). Keep `system` and `tools` byte-identical, and account for **effort-driven cache invalidation**: changing top-level effort/thinking params busts the prefix cache on Anthropic, OpenAI, and Gemini. Use provider-native inline updates where supported (OpenAI Responses `configuration_update` on GPT-6+) or pin effort per route and rely on same-level retries (see [references/policies.md](references/policies.md)).
5. **Enforce a hard budget controller before every uncached call:** Require `max_usd_per_task`, `max_total_usd`, `max_escalations`, `max_attempts_per_task`, and `max_wall_seconds_per_task`. In multi-turn agent loops, pace budget **cumulatively across turns** (remaining spend + growing context), not per isolated call. Never loop past top level; terminate cleanly on budget denial or `blocked`.
6. **Size and freeze the eval set (or use online canary):** Choose non-inferiority `margin` from domain error cost, and size paired tests via **`n ≈ disc * (z_alpha + z_beta)^2 / margin^2`** where `disc` is the discordant task rate between strategies (e.g. `disc=0.05`, `margin=0.02`, 80% power, one-sided `alpha=0.05`: `n ≈ 770`; `n=100` is severely underpowered). Account for stochasticity via repeated runs or task-clustered bootstrap. Freeze `test` with a `config_hash` and add an unseen held-out set for contamination control. *Lightweight production path (when `n >= 500` labeled tasks is infeasible):* run **shadow mode** on live traffic -> **canary** monitoring escalation rate as a leading drift indicator, with automated rollback on error/latency drift (see [references/eval-design.md](references/eval-design.md)).
7. **Compare against real baselines:** Pre-register one primary comparison (e.g. `S4` vs `S2`) to avoid multiple-testing inflation, and apply Holm-Bonferroni to exploratory comparisons (`S1` cheap, `S2` strongest, `S3` static router, `S4` oracle cascade, `S8` deployable cascade). Always score final accuracy with the oracle and report both the `S4` vs `S8` gap and **harmful flip rate**.
8. **Decide strictly from confidence intervals:** Adopt the cascade only if accuracy is non-inferior (one-sided 95% CI lower bound `> -margin`), `p95` latency meets SLO, and paired bootstrap cost reduction meets target. Report negative or inconclusive results honestly.

## Pitfalls
- **Escalating without a verified signal** raises cost and tail latency without reliably improving quality.
- **Narrow tier price ratios (`< 2x`)** kill cost savings even when `L0` solves >50% of tasks.
- **Hidden verifier cost/latency:** Expensive test suites or slow sandboxes can exceed LLM savings if `v` and `v_ms` are omitted from traces.
- **Top-level effort switches bust prompt cache:** Changing `output_config.effort`, `reasoning.effort`, or `thinking_config.thinking_level` mid-conversation rewrites the cached prefix unless using inline updates (e.g. OpenAI `configuration_update`). Always verify `cache_read` on live traces.
- **Harmful flips & deployable verifier blind spots:** Noisy verifiers can overwrite a correct `L0` answer with a wrong `L2` answer, while syntactic/non-empty + `k=3` self-consistency checks miss silent logical bugs (measured `20.6%` recall on text-to-SQL).
- **Contaminated public benchmarks:** Public dev splits can overstate `L0` pass rates; validate on an unseen held-out set.

## References & Templates
- Signal catalog & calibration: [references/signals.md](references/signals.md)
- Policy matrix (`P0`–`P4`, `P2b`) & stop rules: [references/policies.md](references/policies.md)
- Verifier patterns & sandbox security: [references/verifiers.md](references/verifiers.md)
- Power sizing, paired tests, & online rollout: [references/eval-design.md](references/eval-design.md)
- Behavioral test scenarios: [tests/scenarios.md](tests/scenarios.md)
- Scripts & templates: [scripts/estimate_cost.py](scripts/estimate_cost.py), [scripts/pareto_plot.py](scripts/pareto_plot.py), [templates/levels.yaml](templates/levels.yaml), [templates/trace_schema.json](templates/trace_schema.json), [templates/policy_skeleton.py](templates/policy_skeleton.py)
