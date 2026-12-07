import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from aec.config import load_levels_config


def _load_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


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

    # 3. Verify harmful flip detection, verifier cost/latency, and policy_skeleton budget gate
    est_mod = _load_module(skill_dir / "scripts" / "estimate_cost.py", "skill_estimate_cost")
    flip_path = tmp_path / "flip.jsonl"
    flip_records = [
        {
            "strategy": "S8",
            "task_id": "t1",
            "step": 0,
            "cost_usd": 0.001,
            "verifier_cost_usd": 0.0005,
            "latency_ms": 100,
            "verifier_latency_ms": 50,
            "action": "escalate",
            "final_status": None,
            "oracle_correct": True,
        },
        {
            "strategy": "S8",
            "task_id": "t1",
            "step": 1,
            "cost_usd": 0.005,
            "verifier_cost_usd": 0.0005,
            "latency_ms": 200,
            "verifier_latency_ms": 50,
            "action": "stop",
            "final_status": "failed",
            "oracle_correct": False,
        },
    ]
    flip_path.write_text("\n".join(json.dumps(r) for r in flip_records) + "\n", encoding="utf-8")
    summary = est_mod.summarize_traces(flip_path)[0]
    assert summary["accuracy"] == 0.0
    assert summary["harmful_flip_rate"] == 1.0
    assert abs(summary["mean_cost_usd"] - 0.007) < 1e-9
    assert summary["p95_latency_ms"] == 400.0

    pol_mod = _load_module(skill_dir / "templates" / "policy_skeleton.py", "skill_policy_skeleton")

    class _CapBudget:
        def authorize(self, spent_usd: float, escalations: int, planned_max_usd: float) -> bool:
            return spent_usd + planned_max_usd <= 0.01

    policy = pol_mod.CascadePolicy(["L0", "L1"], _CapBudget(), max_escalations=1)
    vr_fail = pol_mod.VerifierResult(passed=False, signal="exec_error", detail="bad col")
    assert policy.next("L0", 0, 0.009, 0.005, vr_fail, "SELECT 1").reason == "budget_exceeded"
    vr_blocked = pol_mod.VerifierResult(
        passed=False, signal="blocked", detail="no db", blocked=True
    )
    assert policy.next("L0", 0, 0.0, 0.005, vr_blocked, "").reason == "blocked"
