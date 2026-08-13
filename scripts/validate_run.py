from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval import __version__
from constraint_eval.io_utils import file_sha256, load_jsonl, source_tree_sha256
from constraint_eval.dataset import audit_dataset
from constraint_eval.oracle import canonical_oracle, reference_oracle


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def check(condition: bool, name: str, details: Any, checks: List[Dict[str, Any]]) -> None:
    checks.append({"name": name, "passed": bool(condition), "details": details})


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate a SQLite/JSONL article experiment run.")
    parser.add_argument("--db", required=True)
    parser.add_argument("--export", required=True)
    parser.add_argument("--out", default="results/run_validation.json")
    args = parser.parse_args()

    db_path = Path(args.db)
    export_path = Path(args.export)
    out_path = Path(args.out)
    for var_name, path in (("db", db_path), ("export", export_path), ("out", out_path)):
        if not path.is_absolute():
            resolved = ROOT / path
            if var_name == "db":
                db_path = resolved
            elif var_name == "export":
                export_path = resolved
            else:
                out_path = resolved

    rows = load_jsonl(export_path)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    checks: List[Dict[str, Any]] = []
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        check(integrity == "ok", "sqlite_integrity", integrity, checks)
        experiments = conn.execute("SELECT * FROM experiments").fetchall()
        check(len(experiments) == 1, "single_experiment", len(experiments), checks)
        config = json.loads(experiments[0]["config_json"]) if experiments else {}
        check(config.get("code_version") == __version__, "code_version_matches_runtime", {"run": config.get("code_version"), "runtime": __version__}, checks)
        runtime_source_hash = source_tree_sha256(ROOT)
        check(config.get("source_tree_sha256") == runtime_source_hash, "source_tree_hash_matches_runtime", {"run": config.get("source_tree_sha256"), "runtime": runtime_source_hash}, checks)
        protocol_path = ROOT / "ANALYSIS_PROTOCOL.md"
        runtime_protocol_hash = file_sha256(protocol_path) if protocol_path.exists() else None
        check(config.get("analysis_protocol_sha256") == runtime_protocol_hash, "analysis_protocol_hash_matches_runtime", {"run": config.get("analysis_protocol_sha256"), "runtime": runtime_protocol_hash}, checks)
        db_job_count = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        expected = (
            int(config.get("dataset_case_count", 0))
            * len(config.get("models") or [])
            * sum(int(item.get("variants", 0)) for item in config.get("transforms") or [])
            * int(config.get("repeat", 0))
        )
        check(db_job_count == expected, "planned_job_count", {"expected": expected, "actual": db_job_count}, checks)
        check(len(rows) == db_job_count, "export_matches_database", {"export": len(rows), "database": db_job_count}, checks)
        job_keys = [row.get("job_key") for row in rows]
        check(len(job_keys) == len(set(job_keys)), "unique_job_keys", len(job_keys), checks)
        statuses = Counter(row.get("status") for row in rows)
        check(statuses.get("succeeded", 0) == len(rows), "all_jobs_succeeded", dict(statuses), checks)

        # Transformation integrity and oracle preservation.
        semantic_oracle_mismatches = []
        visible_oracle_mismatches = []
        prompt_noops = []
        duplicate_variants = []
        by_case: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_case[str(row.get("case_id"))].append(row)
            payload = row.get("payload") or {}
            case = payload.get("case") or {}
            transformed = payload.get("transformed_case") or {}
            if canonical_oracle(case) != canonical_oracle(transformed):
                semantic_oracle_mismatches.append([row.get("case_id"), row.get("transform"), row.get("variant_idx")])
            if row.get("transform") != "label_rotation" and reference_oracle(case) != reference_oracle(transformed):
                visible_oracle_mismatches.append([row.get("case_id"), row.get("transform"), row.get("variant_idx")])
        for case_id, group in by_case.items():
            originals = [r for r in group if r.get("transform") == "original" and int(r.get("variant_idx", 0)) == 0]
            if originals:
                original_hash = originals[0].get("prompt_hash")
                for row in group:
                    if row.get("transform") != "original" and row.get("prompt_hash") == original_hash:
                        prompt_noops.append([case_id, row.get("transform"), row.get("variant_idx")])
            grouped: Dict[str, Dict[int, str]] = defaultdict(dict)
            for row in group:
                grouped[str(row.get("transform"))][int(row.get("variant_idx", 0))] = str(row.get("prompt_hash"))
            for transform, variants in grouped.items():
                if len(variants) > 1 and len(set(variants.values())) != len(variants):
                    duplicate_variants.append([case_id, transform])
        check(not semantic_oracle_mismatches, "semantic_oracle_preserved_under_transforms", semantic_oracle_mismatches, checks)
        check(not visible_oracle_mismatches, "visible_oracle_preserved_except_label_rotation", visible_oracle_mismatches, checks)
        check(not prompt_noops, "non_original_prompts_are_nonidentity", prompt_noops, checks)
        check(not duplicate_variants, "variants_have_distinct_prompts", duplicate_variants, checks)

        # Original + three label rotations must expose the same SAT solution under A/B/C/D.
        configured_rotations = {
            str(item.get("name")): int(item.get("variants", 0))
            for item in config.get("transforms") or []
        }
        if configured_rotations.get("label_rotation") == 3 and configured_rotations.get("original") == 1:
            label_rotation_coverage_errors = []
            rotation_groups: Dict[Tuple[str, str, int], List[Dict[str, Any]]] = defaultdict(list)
            for row in rows:
                if row.get("transform") in {"original", "label_rotation"}:
                    rotation_groups[(str(row.get("model")), str(row.get("case_id")), int(row.get("repeat_idx", 0)))].append(row)
            for key, group in rotation_groups.items():
                if len(group) != 4:
                    label_rotation_coverage_errors.append([*key, "row_count", len(group)])
                    continue
                expected_labels = []
                expected_option_ids = []
                is_unsat = None
                for row in group:
                    payload = row.get("payload") or {}
                    transformed = payload.get("transformed_case") or {}
                    expected, _valid = reference_oracle(transformed)
                    canonical_expected, _canonical_valid = canonical_oracle(transformed)
                    expected_labels.append(expected)
                    expected_option_ids.append(canonical_expected)
                    is_unsat = bool(transformed.get("is_intended_unsat"))
                if is_unsat:
                    if set(expected_labels) != {"NONE"} or set(expected_option_ids) != {"NONE"}:
                        label_rotation_coverage_errors.append([*key, "unsat_rotation", expected_labels, expected_option_ids])
                else:
                    if set(expected_labels) != {"A", "B", "C", "D"} or len(set(expected_option_ids)) != 1:
                        label_rotation_coverage_errors.append([*key, "sat_rotation", expected_labels, expected_option_ids])
            check(not label_rotation_coverage_errors, "label_rotation_counterbalancing", label_rotation_coverage_errors, checks)
        else:
            check(True, "label_rotation_counterbalancing_not_applicable", configured_rotations, checks)

        # Exact repeats must share prompt hashes.
        repeat_hash_mismatches = []
        repeat_groups: Dict[Tuple[str, str, int, str], set[str]] = defaultdict(set)
        for row in rows:
            repeat_groups[(str(row.get("model")), str(row.get("transform")), int(row.get("variant_idx", 0)), str(row.get("case_id")))].add(str(row.get("prompt_hash")))
        for key, hashes in repeat_groups.items():
            if len(hashes) > 1:
                repeat_hash_mismatches.append([*key, sorted(hashes)])
        check(not repeat_hash_mismatches, "repeat_prompt_hash_consistency", repeat_hash_mismatches, checks)

        # Evaluation-state invariants for the Alpha 8 choice-only primary task.
        evaluation_invariant_errors = []
        for row in rows:
            evaluation = row.get("evaluation") or {}
            eligible = evaluation.get("lh_eligible")
            lh = evaluation.get("logical_hallucination")
            raw_schema_valid = evaluation.get("raw_schema_valid", evaluation.get("schema_valid"))
            strict_output_valid = evaluation.get("strict_output_valid")
            format_failure = evaluation.get("format_failure")
            if eligible is True and lh not in {True, False}:
                evaluation_invariant_errors.append([row.get("job_key"), "eligible_without_binary_lh", lh])
            if eligible is not True and lh is not None:
                evaluation_invariant_errors.append([row.get("job_key"), "ineligible_with_lh", lh])
            if bool(format_failure) == bool(strict_output_valid):
                evaluation_invariant_errors.append([row.get("job_key"), "format_strict_output_inconsistency", format_failure, strict_output_valid])
            if strict_output_valid is True and raw_schema_valid is not True:
                evaluation_invariant_errors.append([row.get("job_key"), "strict_without_schema", strict_output_valid, raw_schema_valid])
            obsolete = {
                "reported_violated_constraints",
                "reported_constraint_ids_valid",
                "violation_report_exact_match",
                "semantic_output_contract_compliance",
                "semantic_output_contract_rule",
            } & set(evaluation)
            if obsolete:
                evaluation_invariant_errors.append([row.get("job_key"), "obsolete_self_report_fields_present", sorted(obsolete)])
            error_type = evaluation.get("decision_error_type")
            expected_error_type = None
            if format_failure:
                expected_error_type = "format_failure"
            elif evaluation.get("decision_accuracy") is True:
                expected_error_type = "correct"
            elif evaluation.get("false_none") is True:
                expected_error_type = "false_none"
            elif evaluation.get("invalid_candidate") is True:
                expected_error_type = "invalid_candidate"
            elif evaluation.get("valid_candidate") is True:
                expected_error_type = "valid_but_suboptimal"
            else:
                expected_error_type = "other_invalid_decision"
            if error_type != expected_error_type:
                evaluation_invariant_errors.append([row.get("job_key"), "decision_error_type_mismatch", error_type, expected_error_type])

            if strict_output_valid is True:
                try:
                    raw_obj = json.loads(str(row.get("raw_response") or ""))
                except json.JSONDecodeError:
                    raw_obj = None
                if not isinstance(raw_obj, dict) or set(raw_obj) != {"choice"}:
                    evaluation_invariant_errors.append([row.get("job_key"), "strict_output_keyset_not_choice_only", raw_obj])
        check(not evaluation_invariant_errors, "alpha8_evaluation_state_invariants", evaluation_invariant_errors, checks)

        # Coverage report, not a pass/fail constraint for arbitrary runs.
        unique_cases = {}
        for row in rows:
            payload = row.get("payload") or {}
            case = payload.get("case") or {}
            unique_cases[str(case.get("case_id"))] = case
        if len(unique_cases) == 240 and all(c.get("dataset_version") == "article-balanced-v3" for c in unique_cases.values()):
            dataset_audit = audit_dataset(list(unique_cases.values()), raise_on_error=False)
            check(dataset_audit.get("overall_pass") is True, "full_dataset_shortcut_audit", dataset_audit, checks)
        else:
            dataset_audit = None
            check(True, "full_dataset_shortcut_audit_not_applicable", {"case_count": len(unique_cases)}, checks)

        coverage = {
            "case_count": len(unique_cases),
            "domains": Counter(c.get("domain") for c in unique_cases.values()),
            "complexities": Counter(c.get("complexity_level") for c in unique_cases.values()),
            "satisfiability": Counter("UNSAT" if c.get("is_intended_unsat") else "SAT" for c in unique_cases.values()),
            "expected_choices": Counter((c.get("oracle") or {}).get("expected_choice") for c in unique_cases.values()),
            "valid_choice_counts": Counter(len((c.get("oracle") or {}).get("valid_choices") or []) for c in unique_cases.values()),
        }

        retries = sum(int(row.get("retry_count", 0)) for row in rows)
        stale_resets = sum(int(row.get("stale_reset_count", 0)) for row in rows)
        result = {
            "overall_pass": all(item["passed"] for item in checks),
            "checks": checks,
            "coverage": {key: dict(value) if isinstance(value, Counter) else value for key, value in coverage.items()},
            "infrastructure": {
                "total_attempts": sum(int(row.get("attempts", 0)) for row in rows),
                "retry_events": retries,
                "stale_running_resets": stale_resets,
                "jobs_with_retry": sum(1 for row in rows if int(row.get("retry_count", 0)) > 0),
                "jobs_with_stale_reset": sum(1 for row in rows if int(row.get("stale_reset_count", 0)) > 0),
            },
            "dataset_audit": dataset_audit,
            "config": config,
        }
    finally:
        conn.close()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=dict), encoding="utf-8")
    print(json.dumps({"overall_pass": result["overall_pass"], "out": str(out_path)}, indent=2))
    if not result["overall_pass"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
