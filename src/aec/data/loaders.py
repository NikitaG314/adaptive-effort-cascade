import json
from pathlib import Path
from typing import Any

from aec.models import Task


def _format_tables_schema(tables_entry: dict[str, Any]) -> str:
    """Format Spider/BIRD tables.json schema entry into a compact DDL-like string."""
    table_names: list[str] = tables_entry.get("table_names_original", [])
    col_names: list[tuple[int, str]] = tables_entry.get("column_names_original", [])
    col_types: list[str] = tables_entry.get("column_types", [])
    lines: list[str] = []
    for idx, tname in enumerate(table_names):
        cols = [
            f"{cname} {col_types[c_idx] if c_idx < len(col_types) else 'TEXT'}"
            for c_idx, (t_idx, cname) in enumerate(col_names)
            if t_idx == idx
        ]
        lines.append(f"CREATE TABLE {tname} ({', '.join(cols)});")
    return "\n".join(lines)


def prepare_spider(raw_dir: Path, out_jsonl: Path) -> list[Task]:
    """Convert raw Spider dev.json + tables.json into normalized Task JSONL."""
    dev_path = raw_dir / "dev.json"
    tables_path = raw_dir / "tables.json"
    if not dev_path.exists() or not tables_path.exists():
        raise FileNotFoundError(
            f"Expected Spider dev.json and tables.json in {raw_dir}. See src/aec/data/README.md."
        )

    tables_list: list[dict[str, Any]] = json.loads(tables_path.read_text(encoding="utf-8"))
    schemas = {entry["db_id"]: _format_tables_schema(entry) for entry in tables_list}
    examples: list[dict[str, Any]] = json.loads(dev_path.read_text(encoding="utf-8"))

    tasks: list[Task] = []
    for i, ex in enumerate(examples):
        db_id = str(ex["db_id"])
        tasks.append(
            Task(
                id=f"spider_{i}",
                dataset="spider",
                difficulty=str(ex.get("hardness", "unknown")).lower(),
                question=str(ex["question"]),
                db_id=db_id,
                schema_text=schemas.get(db_id, ""),
                gold_sql=str(ex["query"]),
            )
        )

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with out_jsonl.open("w", encoding="utf-8") as f:
        for t in tasks:
            f.write(t.model_dump_json() + "\n")
    return tasks


def prepare_bird(raw_dir: Path, out_jsonl: Path) -> list[Task]:
    """Convert raw BIRD dev.json + dev_tables.json into normalized Task JSONL."""
    dev_path = raw_dir / "dev.json"
    tables_path = raw_dir / "dev_tables.json"
    if not dev_path.exists() or not tables_path.exists():
        raise FileNotFoundError(
            f"Expected BIRD dev.json and dev_tables.json in {raw_dir}. See src/aec/data/README.md."
        )

    tables_list: list[dict[str, Any]] = json.loads(tables_path.read_text(encoding="utf-8"))
    schemas = {entry["db_id"]: _format_tables_schema(entry) for entry in tables_list}
    examples: list[dict[str, Any]] = json.loads(dev_path.read_text(encoding="utf-8"))

    tasks: list[Task] = []
    for i, ex in enumerate(examples):
        db_id = str(ex["db_id"])
        question = str(ex["question"])
        evidence = str(ex.get("evidence", "")).strip()
        full_q = f"{question}\nEvidence: {evidence}" if evidence else question
        tasks.append(
            Task(
                id=f"bird_{ex.get('question_id', i)}",
                dataset="bird",
                difficulty=str(ex.get("difficulty", "unknown")).lower(),
                question=full_q,
                db_id=db_id,
                schema_text=schemas.get(db_id, ""),
                gold_sql=str(ex["SQL"]),
            )
        )

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with out_jsonl.open("w", encoding="utf-8") as f:
        for t in tasks:
            f.write(t.model_dump_json() + "\n")
    return tasks


def load_tasks_jsonl(path: Path) -> list[Task]:
    tasks: list[Task] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                tasks.append(Task.model_validate_json(line))
    return tasks
