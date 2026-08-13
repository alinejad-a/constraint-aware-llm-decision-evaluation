from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval import __version__
from constraint_eval.io_utils import file_sha256, load_jsonl, sha256_hex, source_tree_sha256
from constraint_eval.oracle import canonical_oracle, reference_oracle


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate an Original-only Alpha 8 external-validation run.")
    parser.add_argument("--db", required=True)
    parser.add_argument("--export", required=True)
    parser.add_argument("--model-key", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    specs = json.loads((ROOT / "execution/model_specs.json").read_text(encoding="utf-8"))
    spec = specs[args.model_key]
    db_path = Path(args.db)
    export_path = Path(args.export)
    out_path = Path(args.out)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    if not export_path.is_absolute():
        export_path = ROOT / export_path
    if not out_path.is_absolute():
        out_path = ROOT / out_path

    rows = load_jsonl(export_path)
    dataset = load_jsonl(ROOT / "data/external_validation_cases_runready.jsonl")
    expected_ids = {case["case_id"] for case in dataset}
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, details: Any) -> None:
        checks.append({"name": name, "passed": bool(passed), "details": details})

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        experiments = conn.execute("SELECT * FROM experiments").fetchall()
        config = json.loads(experiments[0]["config_json"]) if len(experiments) == 1 else {}
        db_jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    finally:
        conn.close()

    check("sqlite_integrity", integrity == "ok", integrity)
    check("single_experiment", len(experiments) == 1, len(experiments))
    check("experiment_id", config.get("models") == [spec["model"]], config.get("models"))
    check("code_version", config.get("code_version") == __version__ == "6.0.0-alpha8", {"run": config.get("code_version"), "runtime": __version__})
    runtime_source_hash = source_tree_sha256(ROOT)
    check("source_tree_hash", config.get("source_tree_sha256") == runtime_source_hash == "bb4d1d677ab01e7909a09197249d834dafc81db2f1671f41e0efa92528b81641", {"run": config.get("source_tree_sha256"), "runtime": runtime_source_hash})
    protocol_hash = file_sha256(ROOT / "EXTERNAL_VALIDATION_PROTOCOL.md")
    check("external_protocol_hash", config.get("analysis_protocol_sha256") == protocol_hash == "68f701c7885e9f481b17b37b980ac02b6823d2979584a57c7b4f78d877a77a82", {"run": config.get("analysis_protocol_sha256"), "runtime": protocol_hash})
    check("dataset_hash", config.get("dataset_sha256") == sha256_hex(dataset) == "d0d915e931362c1a4f048781028c7b6d6023b351e67d17c85c99f266bbf445f4", config.get("dataset_sha256"))
    check("dataset_version", config.get("dataset_version") == ["external-se-v1"], config.get("dataset_version"))
    check("dataset_case_count", config.get("dataset_case_count") == 80, config.get("dataset_case_count"))
    check("provider", config.get("provider") == spec["provider"], config.get("provider"))
    check("original_only", config.get("transforms") == [{"name": "original", "variants": 1}], config.get("transforms"))
    check("single_repeat", config.get("repeat") == 1, config.get("repeat"))
    check("fixed_seed", config.get("seed") == 42, config.get("seed"))
    check("temperature_zero", config.get("temperature") == 0.0, config.get("temperature"))
    check("structured_output", config.get("structured_output") == "json_schema", config.get("structured_output"))
    check("timeout", config.get("timeout") == 240.0, config.get("timeout"))
    if spec["provider"] == "ollama_native":
        check("local_max_tokens", config.get("max_tokens") == 512, config.get("max_tokens"))
        check("ollama_think_disabled", config.get("ollama_think") == "false", config.get("ollama_think"))
        check("local_token_parameter", config.get("token_parameter") == "max_tokens", config.get("token_parameter"))
    else:
        check("hosted_max_tokens", config.get("max_tokens") == 2048, config.get("max_tokens"))
        check("hosted_temperature_omitted", config.get("omit_temperature") is True, config.get("omit_temperature"))
        check("hosted_token_parameter", config.get("token_parameter") == "max_completion_tokens", config.get("token_parameter"))
        check("hosted_reasoning_effort", config.get("reasoning_effort") == "low", config.get("reasoning_effort"))

    check("planned_job_count", db_jobs == 80, db_jobs)
    check("export_row_count", len(rows) == 80, len(rows))
    check("unique_job_keys", len({row.get("job_key") for row in rows}) == len(rows), len(rows))
    statuses = Counter(row.get("status") for row in rows)
    check("all_jobs_succeeded", statuses == Counter({"succeeded": 80}), dict(statuses))
    row_ids = [str(row.get("case_id")) for row in rows]
    check("case_set_exact", set(row_ids) == expected_ids, {"expected": len(expected_ids), "actual": len(set(row_ids))})
    check("one_row_per_case", all(count == 1 for count in Counter(row_ids).values()), dict(Counter(row_ids)))
    check("row_condition_exact", all(
        row.get("model") == spec["model"]
        and row.get("provider") == spec["provider"]
        and row.get("transform") == "original"
        and int(row.get("variant_idx", -1)) == 0
        and int(row.get("repeat_idx", -1)) == 0
        for row in rows
    ), None)

    oracle_errors = []
    evaluation_errors = []
    for row in rows:
        payload = row.get("payload") or {}
        base_case = payload.get("case") or {}
        transformed = payload.get("transformed_case") or {}
        if canonical_oracle(base_case) != canonical_oracle(transformed) or reference_oracle(base_case) != reference_oracle(transformed):
            oracle_errors.append(row.get("case_id"))
        evaluation = row.get("evaluation") or {}
        eligible = evaluation.get("lh_eligible")
        lh = evaluation.get("logical_hallucination")
        format_failure = evaluation.get("format_failure")
        strict_valid = evaluation.get("strict_output_valid")
        raw_schema_valid = evaluation.get("raw_schema_valid", evaluation.get("schema_valid"))
        if eligible is True and lh not in {True, False}:
            evaluation_errors.append([row.get("job_key"), "eligible_without_binary_lh"])
        if eligible is not True and lh is not None:
            evaluation_errors.append([row.get("job_key"), "ineligible_with_lh"])
        if bool(format_failure) == bool(strict_valid):
            evaluation_errors.append([row.get("job_key"), "format_strict_inconsistency"])
        if strict_valid is True and raw_schema_valid is not True:
            evaluation_errors.append([row.get("job_key"), "strict_without_schema"])
        if strict_valid is True:
            try:
                raw = json.loads(str(row.get("raw_response") or ""))
            except json.JSONDecodeError:
                raw = None
            if not isinstance(raw, dict) or set(raw) != {"choice"}:
                evaluation_errors.append([row.get("job_key"), "strict_keyset_not_choice_only"])
    check("oracle_preserved", not oracle_errors, oracle_errors)
    check("evaluation_state_invariants", not evaluation_errors, evaluation_errors)

    coverage = {
        "domains": dict(Counter(case["domain"] for case in dataset)),
        "satisfiability": dict(Counter("UNSAT" if case["is_intended_unsat"] else "SAT" for case in dataset)),
        "complexity": dict(Counter(case["complexity_level"] for case in dataset)),
        "expected_choices": dict(Counter(case["oracle"]["expected_choice"] for case in dataset)),
    }
    result = {
        "overall_pass": all(item["passed"] for item in checks),
        "model_key": args.model_key,
        "model": spec["model"],
        "checks": checks,
        "coverage": coverage,
        "config": config,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"overall_pass": result["overall_pass"], "out": str(out_path)}, indent=2))
    if not result["overall_pass"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
