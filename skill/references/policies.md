# Escalation Policies (`P0`–`P4`, `P2b`)

All policies operate inside the same bounded solve loop (`Router -> BudgetController.authorize -> Cache/Executor -> Verifier -> TraceLogger -> EscalationPolicy.next`). They differ only in how they react to failures.

## Policy Comparison Matrix

| Policy | Strategy IDs | Ladder / Mechanism | Best When | Cost / Latency / Cache Tradeoffs |
|---|---|---|---|---|
| **P0 Fixed** | `S1` (`L0`), `S2` (`L3`) | Single attempt at one fixed level; never escalates. | Baselines, or when `L0` accuracy is already within margin or `L0` fails so often that cascading wastes money. | Zero wasted spend, predictable p95 latency, simplest ops. Overpays (`S2`) or underperforms (`S1`). |
| **P1 StaticRoute** | `S3` | Rule-based `StaticRouter` estimates task difficulty upfront (`easy -> L0`, `medium -> L1`, `hard -> L2`, `extra -> L3`); single attempt, no escalation. | Objective verifier is unavailable or too slow, yet task complexity has strong observable upfront cues (table count, keywords, prompt length). | Single-call latency (no multi-hop tail latency), zero wasted spend. Cannot recover from misrouted tasks. Thresholds must be tuned on `dev` only. |
| **P2 Cascade** | `S4` (oracle), `S8` (deployable) | Starts at `L0`; on verifier failure, escalates `L0 -> L1 -> L2 -> L3` with verifier error feedback. | Default starting policy whenever an objective verifier exists and a large share of tasks pass at `L0`/`L1`. | Changing top-level effort (`L0 -> L1`) busts prompt cache on most APIs unless using inline effort updates; higher p95/p99 latency on hard tasks and wasted spend on failed lower steps. |
| **P2b Cascade-skip** | `S7` | Same as `P2`, configured with `ladder: [L0, L2, L3]` (skips `L1`). | Testing `H2`: whether raising reasoning effort on a small model (`L1`) beats jumping straight to a stronger model (`L2`). | Saves one latency hop when `L1` rarely rescues `L0` failures; both `L0 -> L1` (top-level effort bump) and `L0 -> L2` (model switch) rewrite prompt cache unless inline updates are used. |
| **P3 / P3b SelfEscalate** | `S5` (with verifier), `S5b` (tool-only) | Exposes an `escalate(reason, required_level)` tool. `P3` combines tool + verifier; `P3b` relies on tool alone. | Research control (`H3`) or logging model uncertainty alongside a hard verifier (`P3`). **Never ship `P3b` to production.** | `P3b` is vulnerable to both under-escalation (confident errors; `0.0%` escalations measured in `klio-heldout-test`) and over-escalation. |
| **P4 CascadeScaffold** | `S6` | At each level: `retries_with_feedback` same-level retry -> `best_of_n` same-level sampling -> only then escalate to next tier. | Strong verifier with high error-recovery from feedback (e.g. compiler/SQL error messages) and steep price gap (`>= 5x`) between `L0` and `L3`. | **Most cache-friendly local TTC** (`L0 -> L0` keeps model and effort fixed, maximizing `cache_read`), but increases attempt count and tail latency (`p95`/`p99`) significantly on hard tasks. |

## Mandatory Stop Rules (Every Policy)

1. **Verifier passed** -> stop immediately (`final_status="passed"`).
2. **Blocked failure (Gate 2)** -> missing database, empty schema, or missing tool -> stop immediately (`final_status="blocked"`, zero escalations).
3. **Budget denied** -> `BudgetController.authorize` returns `False` on `max_usd_per_task`, `max_total_usd`, `max_attempts_per_task`, `max_escalations`, or `max_wall_seconds_per_task` -> stop immediately (`final_status="budget_exceeded"`).
4. **Escalation cap or top of ladder reached** -> stop (`final_status="failed"`). Never loop indefinitely at `L3`.
5. **Multi-turn agent pacing** -> in multi-step agent loops, pass cumulative `spent_usd`, `elapsed_s`, and growing context length into routing/budget checks rather than evaluating each prompt in isolation.

## Prompt Caching & Provider Effort Rules (Verified 2026)

Keep `system` and `tools` byte-identical and append prior output + sanitized `VerifierResult.detail` inside the user/feedback block. **Do not assume `L0 -> L1` preserves prompt cache** — verify `cache_read > 0` after every lever change:

| Provider | Current Effort / Thinking Params | Prompt Cache Behavior on Effort Switch |
|---|---|---|
| **Anthropic** (Messages API) | `thinking: {type: "adaptive"}` + `output_config: {effort: low\|medium\|high\|xhigh\|max}` (`budget_tokens` & `temperature`/`top_p`/`top_k` deprecated/removed on newer models) | Top-level `output_config.effort` and `thinking` participate in the cache key and **invalidate** the prefix cache. Pin effort per route, use top-level `cache_control: {type: "ephemeral", ttl: "5m"\|"1h"}`, and use `inline-tools` beta for mid-run tool edits. |
| **OpenAI** (Responses API) | `reasoning: {effort: minimal\|low\|medium\|high}` (Chat Completions uses `reasoning_effort`) | Top-level `reasoning.effort` changes **invalidate** the hidden system-prompt cache. On GPT-6+ Responses API, keep top-level effort fixed and append `{"type": "configuration_update", "reasoning": {"effort": "high"}}` to `input` to preserve the cached prefix. |
| **Google Gemini** (`google-genai`) | `thinking_config: {thinking_level: MINIMAL\|LOW\|MEDIUM\|HIGH\|XHIGH}` (replaces `thinking_budget` on Gemini 3/4) | Implicit caching (up to 90–95% discount) requires identical static prefix and uniform config/tools; changing `thinking_level` across calls can miss the implicit cache. |

**Cache-preservation order:** Same-level retry/`best_of_n` (`L0 -> L0`) preserves cache -> inline effort update (`configuration_update`) preserves cache where supported -> top-level effort bump (`L0 -> L1`) or model jump (`L1 -> L2`) pays a prefix rewrite.

## Measured Tradeoffs (`docs/RESULTS.md`, `klio-heldout-test`, `n=76`)

Frozen unseen logistics SQL benchmark (`L0`/`L1`: `GLM-5.3-Flash` `$0.15/$0.50`, `L2`/`L3`: `DeepSeek V4.1 Flash` `$0.15/$0.60`, `1.2x` output price ratio):

| Strategy | Policy / Verifier | Accuracy (%) | Mean Cost ($) | p95 Latency (ms) | Takeaway |
|---|---|---:|---:|---:|---|
| `S1` | `P0` fixed `L0` | 55.3 | 0.000121 | 1,515 | Cheap/fast floor; 0% on `extra`. |
| `S2` | `P0` fixed `L3` | 63.2 | 0.000294 | 4,059 | Single-shot ceiling without feedback. |
| `S3` | `P1` static router | 63.2 | 0.000305 | 4,186 | Single-hop latency; matched `S2` without escalations. |
| `S4` | `P2` oracle cascade | **81.6** | 0.001490 | 47,920 | `+18.4 pp` over `S2`, but `-406.5%` cost delta due to narrow `1.2x` price ratio. |
| `S5b` | `P3b` tool-only | 55.3 | 0.000148 | 1,207 | `0.0%` escalations (`0/76`); confirms `H3` negative control. |
| `S6` | `P4` oracle scaffold | **93.4** | 0.005507 | 237,094 | Highest accuracy (`100%` easy/med/hard), severe tail latency & cost. |
| `S7` | `P2b` skip-`L1` | 75.0 | 0.001318 | 55,425 | `-6.6 pp` below `S4` (Holm `p=0.125`, inconclusive). |
| `S8` | `P2` deployable | 59.2 | 0.000499 | 5,759 | `100%` precision, `20.6%` recall; `-22.4 pp` gap vs `S4` oracle. |
