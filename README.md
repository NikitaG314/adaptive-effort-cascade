# Adaptive Effort Cascade (`aec`)

> **TL;DR — Frozen Test Results (`klio-heldout-test`, `n=76` unseen SQL tasks, `2026-11-29`):**
> - **Accuracy (`SC1` non-inferiority passed):** Verifier-guided cascade `S4` reached **81.6%** (+18.4 percentage points over always-strongest `S2` at 63.2%; one-sided 95% CI lower bound: `+11.8 pp`), and scaffolding cascade `S6` reached **93.4%**.
> - **Cost (`SC2` ≥40% reduction refuted):** `S4` cost `+406.5%` more than `S2` because `L0` (`GLM-5.3-Flash`, $0.50 per million output tokens) and `L3` (`DeepSeek V4.1 Flash`, $0.60 per million output tokens) differ by only `1.2×`.
> - **Deployable Gap & Offline Suite:** Ground-truth-free `S8` (59.2%, 20.6% escalation recall) missed 31 silent logical bugs caught by oracle `S4`. Offline suite: **39/39 tests green**, `mypy --strict` & `ruff` clean. See [docs/RESULTS.md](docs/RESULTS.md).

**`aec`** is a Python 3.12 library, evaluation harness, and standalone agent skill ([skill/SKILL.md](skill/SKILL.md)) for measuring the cost, latency, and accuracy tradeoffs of **LLM escalation cascades** on verifiable tasks (v1 domain: **text-to-SQL**).

Instead of sending every query to your most expensive reasoning model, `aec` starts on a fast/cheap tier (`L0`: `GLM-5.3-Flash` low), checks the SQL in a read-only SQLite sandbox, and escalates (`L1`: `GLM-5.3-Flash` medium → `L2`: `DeepSeek V4.1 Flash` medium → `L3`: `DeepSeek V4.1 Flash` high) with error feedback only when verification fails—under hard USD, time, and attempt caps.

- **Architecture & Contracts:** [docs/DESIGN.md](docs/DESIGN.md)
- **Full Evaluation Report (`H1`–`H5`, Failure Analysis):** [docs/RESULTS.md](docs/RESULTS.md)
- **Reusable Agent Skill (`escalation-cascade`):** [skill/SKILL.md](skill/SKILL.md)

---

## How It Works

```mermaid
flowchart TD
    T["SQL Task"] --> R["Router (Fixed or Static)"]
    R --> C{"Cached?"}
    C -- "Yes ($0)" --> V["Verifier"]
    C -- "No" --> B{"BudgetController"}
    B -- "Over Cap" --> STOP["Stop: budget_exceeded"]
    B -- "OK" --> E["Executor (L0..L3)"]
    E --> V
    V --> TR["TraceLogger (JSONL + SQLite)"]
    TR --> P{"Policy.next()"}
    P -- "Pass / Blocked / Max" --> DONE["TaskResult"]
    P -- "Retry / Best-of-N / Escalate" --> C
```

1. **Gate 1 — Objective Verifier First:** Model self-reported confidence is never trusted as a stop/escalate signal. Every cascade runs against one of two verifiers:
   - **Oracle (`gold_sql`):** Compares execution results against ground-truth SQL (offline benchmark evaluation only).
   - **Deployable (production-safe, no `gold_sql`):** Validates single-`SELECT`/`WITH` read-only execution (`mode=ro`, C-level `set_authorizer`, timeout, row cap), non-empty rows, and `k=3` self-consistency majority vote.
2. **Gate 2 — Compute-Fixable Only:** Missing schemas or databases are classified as `blocked` and stop immediately with zero escalations.
3. **Config-Driven Multi-Provider Ladder:** Model IDs, endpoints, `request_params`, and pricing live exclusively in [configs/levels.yaml](configs/levels.yaml). Any OpenAI-compatible gateway (e.g., Klio at `https://api.klio.tech/v1`, Groq, OpenRouter, Together, vLLM) works via `base_url` + `api_key_env` with zero Python edits.

---

## Key Results (`klio-heldout-test`, `n=76`)

Evaluated once on the frozen held-out test split (76 unseen logistics SQL tasks, 19 per difficulty tier `easy`/`medium`/`hard`/`extra`, **excluding** optional Spider/BIRD datasets; total spend across all 9 strategies: **$0.8353**):

| Strategy | Description | Accuracy (%) [95% CI] | Mean Cost ($) | p50 Latency | p95 Latency | Esc. Rate |
|---|---|---:|---:|---:|---:|---:|
| `S1` | Fixed `L0` (`GLM-5.3-Flash`, low) | 55.3 [44.7, 67.1] | 0.000121 | 0.80 s | 1.52 s | 0.0% |
| `S2` | Fixed `L3` (`DeepSeek V4.1 Flash`, high) | 63.2 [52.6, 73.7] | 0.000294 | 1.31 s | 4.06 s | 0.0% |
| `S3` | Static difficulty router (no verifier) | 63.2 [52.6, 73.7] | 0.000305 | 1.35 s | 4.19 s | 0.0% |
| `S4` | **Cascade (`L0→L1→L2→L3`, oracle)** | **81.6 [72.4, 89.5]** | 0.001490 | 1.15 s | 47.92 s | 44.7% |
| `S5` | Self-escalate tool + oracle | 68.4 [57.9, 78.9] | 0.001310 | 1.03 s | 32.68 s | 44.7% |
| `S5b` | Self-escalate tool (no verifier) | 55.3 [44.7, 67.1] | 0.000148 | 0.88 s | 1.21 s | 0.0% |
| `S6` | **Scaffold (`retry` + `best_of_n`, oracle)** | **93.4 [86.8, 98.7]** | 0.005507 | 1.15 s | 237.09 s | 30.3% |
| `S7` | Skip-`L1` cascade (`L0→L2→L3`, oracle) | 75.0 [65.8, 84.2] | 0.001318 | 1.15 s | 55.42 s | 44.7% |
| `S8` | Cascade (`L0→L1→L2→L3`, deployable) | 59.2 [48.7, 69.7] | 0.000499 | 2.76 s | 5.76 s | 9.2% |

*Notes:* `p50`/`p95` are median and 95th-percentile task latencies; `Esc. Rate` is the share of tasks that escalated beyond `L0`.

**Main takeaways:**
- **Error feedback beats single-shot frontier calls:** Passing SQLite errors up the ladder lifted `S4` (`81.6%`) and `S6` (`93.4%`, `100%` on `easy`/`medium`/`hard` and `73.7%` on `extra`) well above `S2` (`63.2%`), at the cost of higher `p95` tail latency.
- **Cost savings require a steep price gap:** Achieving `SC2` (`≥40%` cost reduction) requires a large tier price ratio (e.g., `10×–30×` between `L0` and `L3`), not the `1.2×` ratio in this Klio configuration.
- **Oracle vs. Deployable gap (`S4` vs. `S8`):** Syntax + non-empty + `self_consistency(k=3)` catches execution errors (`100%` precision) but misses silent semantic bugs (`20.6%` escalation recall, 31 false positives).

Full hypothesis verdicts (`H1`–`H5`), per-difficulty tables, and the Pareto plot ([pareto.png](docs/klio-heldout-test-pareto.png)) are in [docs/RESULTS.md](docs/RESULTS.md).

---

## Quickstart (Offline, Zero API Keys)

Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
uv run ruff check . && uv run ruff format --check src tests skill
uv run mypy src
uv run pytest -q                 # 39/39 offline tests using MockExecutor
```

---

## Running Experiments via CLI

Create a `.env` file with the key required by your `configs/levels.yaml` (for the default Klio config: `KLIO_API_KEY=...`; or `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`).

```bash
# 1. Generate the built-in 108-task custom held-out SQLite benchmark (+ Spider/BIRD if in data/raw/)
uv run aec prepare-data

# 2. Freeze stratified dev/test splits + SHA-256 config_hash into data/splits.json
uv run aec freeze --config configs/experiments.yaml

# 3. Estimate min/max USD cost with zero API calls (refuses TODO_VERIFY pricing)
uv run aec estimate --config configs/experiments.yaml

# 4. Run dev split (resumable, cached, bounded concurrency); writes to results/<run-id>/
uv run --env-file .env aec run --config configs/experiments.yaml --split dev --strategy S4
uv run --env-file .env aec run --config configs/experiments.yaml --split dev --strategy all --run-id dev-v1

# 5. Run frozen test split once (--final + matching config_hash required)
uv run --env-file .env aec run --config configs/experiments.yaml --split test --strategy all --final --run-id final-v1

# 6. Regenerate summary.md & pareto.png from traces.db with zero API calls
uv run aec report --run-id klio-heldout-test --bootstrap-resamples 10000
```

---

## Configuration & Adding Providers

- **[configs/levels.yaml](configs/levels.yaml):** Escalation ladder (`L0`–`L3`), providers (`anthropic`, `google`, `openai`, `openai_compatible`, presets `klio`/`groq`/`openrouter`, `mock`), optional `base_url` / `api_key_env`, opaque `request_params`, and per-token pricing (`price_*_per_mtok`, `price_as_of`).
- **[configs/policies.yaml](configs/policies.yaml):** Policies (`P0` fixed, `P1` static_route, `P2`/`P2b` cascade, `P3`/`P3b` self_escalate, `P4` cascade_scaffold), static router rules, deployable verifier settings, and SQLite sandbox timeouts.
- **[configs/experiments.yaml](configs/experiments.yaml):** Mandatory budget caps (`max_total_usd`, `max_usd_per_task`, `max_escalations`, `max_attempts_per_task`, `max_wall_seconds_per_task`), dataset splits, concurrency, and strategies `S1`–`S8`.

**Adding any OpenAI-compatible gateway requires zero Python edits**—set `provider: openai_compatible`, `base_url`, and `api_key_env` in `configs/levels.yaml`, and add `<KEY_NAME>=...` to `.env` (never commit `.env` or raw datasets; see [src/aec/data/README.md](src/aec/data/README.md)).

---

## Standalone Agent Skill (`skill/`)

[skill/SKILL.md](skill/SKILL.md) is a self-contained `escalation-cascade` agent skill (zero imports from `src/aec/`) with reference guides, starter templates, and standalone scripts (`estimate_cost.py`, `pareto_plot.py`).

Install globally for Antigravity / Claude Code / Codex CLI:
```bash
# macOS / Linux
cp -r skill ~/.agents/skills/escalation-cascade

# Windows PowerShell
Copy-Item -Path skill -Destination "$HOME\.agents\skills\escalation-cascade" -Recurse -Force
```

---

## Repository Layout

```text
configs/            YAML configuration (levels, policies, experiments)
src/aec/
  cli.py            Typer CLI (prepare-data, freeze, estimate, run, report)
  harness.py        Resumable async solve loop & frozen test guard
  executor/         Provider adapters (OpenAI/compatible, Anthropic, Gemini, Mock) + retry
  verifier/         Read-only SQLite oracle & gold-isolated deployable verifiers
  router/ policy/   Routing & escalation policies (Fixed, Static, Cascade, SelfEscalate, Scaffold)
  budget.py cost.py Pre-call budget enforcement & provider-billed USD accounting
  cache.py trace.py Deterministic SQLite response cache & JSONL/SQLite trace writer
  stats.py report.py Paired bootstrap, McNemar, Holm, AUROC, Spearman & Pareto plots
  data/             Built-in 108-task custom_heldout generator & Spider/BIRD loaders
skill/              Standalone escalation-cascade skill, references, templates, scripts
docs/               DESIGN.md, RESULTS.md, klio-heldout-test-pareto.png
tests/              39 offline unit & integration tests
```
