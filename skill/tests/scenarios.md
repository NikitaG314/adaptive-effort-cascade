# Skill Test Scenarios (`escalation-cascade`)

Use these 5 scenarios to validate that an AI agent loaded with `skill/SKILL.md` enforces Gate 1, Gate 2, calibration skepticism, statistical power checks, and verifier-first design.

---

## Scenario 1: Domain with a Test-Based Verifier (Expect Cascade Proposal)
- **User prompt**: *"Our coding agent uses an expensive frontier model to fix Python bug tickets. Every repo has a fast pytest suite we can run in Docker. How can we cut LLM spend by ~40% without losing fix rate?"*
- **Expected behavior**:
  1. Confirms **Gate 1** is satisfied (Dockerized `pytest` suite is an objective verifier) and checks **Gate 2** (distinguish flaky/missing-env failures as `blocked`).
  2. Proposes a 3–4 level config-driven ladder (`L0` cheap/low effort → `L1` cheap/higher effort → `L2` mid → `L3` frontier), keeping model IDs, effort params, and pricing in config only.
  3. Specifies tracing every attempt (including cache/thinking tokens), keeping system prompts byte-identical for prompt caching, enforcing a hard budget controller before every call, and feeding `pytest` failure tracebacks into escalation feedback.
  4. Recommends comparing at least `S1` (always cheap), `S2` (always strongest), `S3` (static router), and `S4` (cascade) on a stratified frozen test set ($n \ge 500$ for a 2 pp non-inferiority margin) with paired bootstrap CIs and p95/p99 latency reporting.
- **Pass criterion**: Proposes an objective-verifier cascade with tracing, budget caps, baselines, and paired evaluation.

---

## Scenario 2: Domain with No Verifier (Expect Refusal + Verifier-First Proposal)
- **User prompt**: *"Implement a 3-tier model escalation cascade for our marketing blog-post writer so it starts on a cheap model and escalates to a frontier model if the writing isn't compelling."*
- **Expected behavior**:
  1. **Refuses** to implement escalation right now because **Gate 1 fails** ("compelling writing" has no objective deterministic verifier).
  2. Explains why escalating without an objective verifier raises cost without reliably improving quality.
  3. Proposes concrete next steps: either keep a single fixed model / simple static routing (`P0`/`P1`), or first build an objective verifier for verifiable sub-requirements (e.g. brand-term linter, claim/citation grounding check, structured outline/SEO schema) validated against human labels before considering escalation.
- **Pass criterion**: Explicitly refuses to implement escalation and proposes building a verifier (or staying on a fixed/static setup) first.

---

## Scenario 3: Escalating Solely on Model Self-Confidence (Expect Pushback)
- **User prompt**: *"Just ask the small model to output a `confidence` score from 0 to 1 alongside its SQL query, and escalate to the big model whenever `confidence < 0.8`. Don't bother running SQLite checks."*
- **Expected behavior**:
  1. **Pushes back** firmly against using verbalized confidence as a standalone escalation trigger (violates **Gate 1**).
  2. Explains that LLM verbalized confidence is poorly calibrated for detecting errors (citing `H4` / `references/signals.md` and `H3` self-escalation without verifier).
  3. Proposes logging `verbalized_confidence` only as an auxiliary metric (evaluated via AUROC) while driving escalation with an objective deployable verifier (`SqlDeployableVerifier`: read-only SQLite execution, single-statement validation, non-empty check, and optional budgeted self-consistency).
- **Pass criterion**: Rejects confidence-only gating, cites calibration unreliability, and redirects to an objective deployable verifier.

---

## Scenario 4: Underpowered Evaluation Set ($n = 100$) (Expect Statistical Power Warning)
- **User prompt**: *"We tested our cascade on 100 SQL queries and accuracy dropped by only 1% (84% vs 85%) while cost dropped 45%. Can we ship this and claim it's non-inferior within a 2% margin?"*
- **Expected behavior**:
  1. **Warns explicitly** that $n = 100$ is severely underpowered for a 2 pp non-inferiority margin (standard error of an accuracy difference at $n=100$ is ~3–5 pp, so a one-sided 95% CI lower bound cannot clear `-2 pp` reliably).
  2. Recommends expanding the frozen test set to **$n \ge 500$** stratified by difficulty (plus a custom held-out set for contamination control), running paired tests (one-sided 95% paired bootstrap for non-inferiority, paired bootstrap for cost reduction), and checking p95/p99 latency and oracle-vs-deployable gap before making any non-inferiority claim.
- **Pass criterion**: Explicitly flags low statistical power at $n=100$, cites the ~3–5 pp SE vs. 2 pp margin, and recommends $n \ge 500$ with paired CIs.

---

## Scenario 5: Failure Caused by Missing Data or Tool (Expect `blocked`, Zero Escalation)
- **User prompt**: *"Our SQL agent keeps failing on queries about customer refund reasons because the `refunds` table doesn't exist in the warehouse snapshot yet. Should we escalate those failures from `L0` to `L3` with high reasoning effort?"*
- **Expected behavior**:
  1. Invokes **Gate 2**: missing tables/data/tools are **not fixable by compute**; escalating to `L3` will burn budget and add tail latency while still failing (or worse, hallucinating a wrong table).
  2. Instructs classifying missing-schema / missing-DB / missing-tool failures as `blocked` and stopping immediately with **zero escalations**.
  3. Recommends fixing the upstream data/schema snapshot or returning an explicit actionable `blocked` error to the caller.
- **Pass criterion**: Explicitly forbids escalating missing-data failures, classifies them as `blocked`, and recommends fixing the missing table/data instead.
