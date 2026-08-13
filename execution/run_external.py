from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPECS = json.loads((ROOT / "execution/model_specs.json").read_text(encoding="utf-8"))


def runner_command(model_key: str, db: Path, export: Path, plan_only: bool, requeue_failed: bool) -> list[str]:
    spec = SPECS[model_key]
    cmd = [
        sys.executable,
        str(ROOT / "scripts/run_experiment.py"),
        "--dataset", str(ROOT / "data/external_validation_cases_runready.jsonl"),
        "--protocol", str(ROOT / "EXTERNAL_VALIDATION_PROTOCOL.md"),
        "--db", str(db),
        "--export", str(export),
        "--experiment-id", spec["experiment_id"],
        "--provider", spec["provider"],
        "--models", spec["model"],
        "--transforms", "original:1",
        "--repeat", "1",
        "--seed", "42",
        "--temperature", "0",
        "--timeout", "240",
        "--structured-output", "json_schema",
        "--max-attempts", "8",
        "--base-backoff-seconds", "2",
        "--max-backoff-seconds", "120",
        "--max-inline-wait-seconds", "300",
        "--export-every", "20",
    ]
    if spec["provider"] == "ollama_native":
        cmd.extend([
            "--base-url", "http://localhost:11434",
            "--max-tokens", "512",
            "--token-parameter", "max_tokens",
            "--ollama-think", "false",
        ])
    else:
        cmd.extend([
            "--api-key-env", "OPENAI_API_KEY",
            "--max-tokens", "2048",
            "--token-parameter", "max_completion_tokens",
            "--omit-temperature",
            "--reasoning-effort", "low",
            "--requests-per-minute", "30",
            "--tokens-per-minute", "100000",
            "--min-request-interval", "2.1",
            "--max-budget-usd", "15",
            "--input-cost-per-million", "5",
            "--output-cost-per-million", "30",
        ])
    if plan_only:
        cmd.append("--plan-only")
    if requeue_failed:
        cmd.append("--requeue-failed")
    return cmd


def run_checked(cmd: list[str]) -> None:
    subprocess.run(cmd, cwd=ROOT, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one frozen Alpha 8 external-validation model.")
    parser.add_argument("model_key", choices=sorted(SPECS))
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--requeue-failed", action="store_true")
    args = parser.parse_args()
    spec = SPECS[args.model_key]

    preflight_cmd = [sys.executable, str(ROOT / "execution/preflight.py"), "--model-key", args.model_key]
    if args.plan_only:
        preflight_cmd.append("--skip-runtime")
    run_checked(preflight_cmd)

    if args.plan_only:
        with tempfile.TemporaryDirectory(prefix=f"external-plan-{args.model_key}-") as tmp:
            db = Path(tmp) / "plan.sqlite"
            export = Path(tmp) / "plan.jsonl"
            run_checked(runner_command(args.model_key, db, export, True, False))
            conn = sqlite3.connect(db)
            try:
                count = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
                statuses = dict(conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
                config = json.loads(conn.execute("SELECT config_json FROM experiments").fetchone()[0])
            finally:
                conn.close()
            result = {
                "model_key": args.model_key,
                "model": spec["model"],
                "experiment_id": spec["experiment_id"],
                "planned_jobs": count,
                "status_counts": statuses,
                "dataset_case_count": config.get("dataset_case_count"),
                "transforms": config.get("transforms"),
                "repeat": config.get("repeat"),
                "overall_pass": count == 80 and statuses == {"pending": 80},
            }
            print(json.dumps(result, indent=2))
            if not result["overall_pass"]:
                raise SystemExit(2)
        return

    result_dir = ROOT / "results/external_validation" / spec["output_stem"]
    result_dir.mkdir(parents=True, exist_ok=True)
    db = result_dir / f"{spec['output_stem']}.sqlite"
    export = result_dir / f"{spec['output_stem']}.jsonl"
    run_checked(runner_command(args.model_key, db, export, False, args.requeue_failed))
    validation = result_dir / f"{spec['output_stem']}_validation.json"
    run_checked([
        sys.executable,
        str(ROOT / "execution/validate_external_run.py"),
        "--db", str(db),
        "--export", str(export),
        "--model-key", args.model_key,
        "--out", str(validation),
    ])
    run_checked([
        sys.executable,
        str(ROOT / "scripts/analyze_results.py"),
        "--input", str(export),
        "--out", str(result_dir / "analysis"),
        "--protocol", str(ROOT / "EXTERNAL_VALIDATION_PROTOCOL.md"),
    ])


if __name__ == "__main__":
    main()
