# Adaptive Effort Cascade (`aec`)

> **Result Summary (Status):** Library, multi-provider harness (`Anthropic`, `OpenAI`/OpenAI-compatible, `Mock`), read-only SQLite sandbox, statistical inference suite, and **108-task hand-verified custom held-out SQL benchmark** are complete and offline-tested (`28/28` tests green, `mypy --strict` & `ruff` clean). **Live `S1`–`S8` benchmark numbers are pending** until verified model pricing/parameters are added to `configs/levels.yaml` and the frozen test run is executed with `--final` (no synthetic results are reported; see [docs/RESULTS.md](docs/RESULTS.md)).

`aec` measures whether an LLM escalation ladder (cheap model / low effort → higher effort → stronger model → scaffolding) controlled by an objective verifier matches "always strongest" quality (`SC1`: non-inferior within 2 pp, one-sided 95% CI) at materially lower cost (`SC2`: ≥40% reduction) on text-to-SQL.

- **Architecture & Contracts:** [docs/DESIGN.md](docs/DESIGN.md)
- **Evaluation Report & Hypotheses (`H1`–`H5`):** [docs/RESULTS.md](docs/RESULTS.md)
- **Reusable Agent Skill:** [skill/SKILL.md](skill/SKILL.md)

---

## Quickstart & Offline Verification

Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
uv run ruff check . && uv run ruff format --check src tests
uv run mypy src
uv run pytest -v                 # runs 100% offline with zero API keys
```

## CLI Commands

```bash
# Prepare custom held-out benchmark (+ Spider/BIRD if placed under data/raw/)
uv run aec prepare-data

# Estimate per-strategy costs with zero API calls (refuses TODO_VERIFY pricing)
uv run aec estimate --config configs/experiments.yaml

# Run one or all strategies on dev (resumable, shared cache, bounded concurrency)
uv run aec run --config configs/experiments.yaml --split dev --strategy S4
uv run aec run --config configs/experiments.yaml --split dev --strategy all

# Freeze stratified dev/test splits + config hash into data/splits.json
uv run aec freeze --config configs/experiments.yaml

# Run frozen test split once (--final + matching config_hash strictly required)
uv run aec run --config configs/experiments.yaml --split test --strategy all --final --run-id final-v1

# Regenerate metrics tables (95% CIs, funnel, per-difficulty) & pareto.png with zero API calls
uv run aec report --run-id final-v1 --bootstrap-resamples 10000
```

## Configuration & Providers

- Model IDs, providers (`anthropic`, `openai`, `openai_compatible`, `mock`), opaque `request_params`, and pricing live exclusively in [configs/levels.yaml](configs/levels.yaml). A single ladder may mix providers across levels (resolved via `src/aec/executor/factory.py`).
- Policies (`P0`–`P4`, `P2b`), static router rules, deployable verifier settings, and sandbox timeouts live in [configs/policies.yaml](configs/policies.yaml).
- Mandatory budget caps (`max_total_usd`, `max_usd_per_task`, `max_escalations`, `max_attempts_per_task`, `max_wall_seconds_per_task`) live in [configs/experiments.yaml](configs/experiments.yaml).
- Set API keys via environment variables only (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, optional `OPENAI_BASE_URL`). Never commit `.env` or raw datasets (`src/aec/data/README.md`).
