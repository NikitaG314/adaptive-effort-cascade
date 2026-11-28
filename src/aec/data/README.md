# Datasets (`data/`)

Datasets are **not committed** to this repository (see `AGENTS.md` rule 12).

## Spider 1.0
- Source: https://yale-lily.github.io/spider
- License: CC BY-SA 4.0
- Place `dev.json`, `tables.json`, and `database/<db_id>/<db_id>.sqlite` under `data/raw/spider/`.

## BIRD
- Source: https://bird-bench.github.io/
- License: CC BY-SA 4.0 (verify current terms on the official site before redistribution)
- Place `dev.json`, `dev_tables.json`, and `dev_databases/<db_id>/<db_id>.sqlite` under `data/raw/bird/`.

Run `uv run aec prepare-data` to normalize into `data/processed/`.
