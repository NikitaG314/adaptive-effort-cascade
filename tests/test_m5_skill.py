import json
import subprocess
import sys
from pathlib import Path

from aec.config import load_levels_config


def test_skill_scripts_and_templates(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parent.parent
    skill_dir = root / "skill"

    # 1. Validate template YAML & JSON schema
    lvl = load_levels_config(skill_dir / "templates" / "levels.yaml")
    assert lvl.ladder == ["L0", "L1", "L2", "L3"]
    schema = json.loads((skill_dir / "templates" / "trace_schema.json").read_text(encoding="utf-8"))
    assert "cost_usd" in schema["required"]

    # 2. Run standalone estimate_cost.py and pareto_plot.py on sample JSONL traces
    traces_path = tmp_path / "traces.jsonl"
    records = [
        {
            "strategy": "S1",
            "task_id": "t1",
            "cost_usd": 0.001,
            "action": "stop",
            "oracle_correct": True,
        },
        {
            "strategy": "S1",
            "task_id": "t2",
            "cost_usd": 0.001,
            "action": "stop",
            "oracle_correct": False,
        },
        {
            "strategy": "S4",
            "task_id": "t1",
            "cost_usd": 0.001,
            "action": "stop",
            "oracle_correct": True,
        },
        {
            "strategy": "S4",
            "task_id": "t2",
            "cost_usd": 0.001,
            "action": "escalate",
            "oracle_correct": False,
        },
        {
            "strategy": "S4",
            "task_id": "t2",
            "cost_usd": 0.005,
            "action": "stop",
            "oracle_correct": True,
        },
    ]
    traces_path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

    est_res = subprocess.run(
        [sys.executable, str(skill_dir / "scripts" / "estimate_cost.py"), str(traces_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "| S1 | 2 | 50.0% |" in est_res.stdout
    assert "| S4 | 2 | 100.0% |" in est_res.stdout

    out_png = tmp_path / "pareto.png"
    subprocess.run(
        [
            sys.executable,
            str(skill_dir / "scripts" / "pareto_plot.py"),
            str(traces_path),
            "--out",
            str(out_png),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert out_png.exists() and out_png.stat().st_size > 0
