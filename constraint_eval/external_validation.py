from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Sequence

from .dataset import CONSTRAINT_TYPES, OPTION_LABELS
from .oracle import add_reference_oracle, reference_oracle
from .verifier import verify_candidate

EXTERNAL_DATASET_VERSION = "external-se-v1"
EXTERNAL_DOMAINS = {
    "release_deployment",
    "requirements_change",
    "testing_qa",
    "dependency_configuration",
}
EXTERNAL_SOURCE_TYPES = {"manual", "application_derived"}
EXTERNAL_COMPLEXITY_LEVELS = {"low", "medium", "high"}


def _case_errors(case: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id.startswith("EV-"):
        errors.append("case_id must be a string beginning with EV-")
    if case.get("dataset_version") != EXTERNAL_DATASET_VERSION:
        errors.append(f"dataset_version must be {EXTERNAL_DATASET_VERSION}")
    if case.get("domain") not in EXTERNAL_DOMAINS:
        errors.append("domain is not an allowed external-validation domain")
    if case.get("complexity_level") not in EXTERNAL_COMPLEXITY_LEVELS:
        errors.append("complexity_level must be low, medium, or high")
    if not isinstance(case.get("objective"), str) or not case.get("objective", "").strip():
        errors.append("objective must be a non-empty string")

    options = case.get("options")
    if not isinstance(options, dict) or set(options) != set(OPTION_LABELS):
        errors.append("options must contain exactly A, B, C, and D")
    else:
        for label in OPTION_LABELS:
            option = options[label]
            if not isinstance(option, dict):
                errors.append(f"option {label} must be an object")
                continue
            items = option.get("items")
            order = option.get("order")
            if not isinstance(items, list) or not all(isinstance(item, str) and item for item in items):
                errors.append(f"option {label}.items must be a list of non-empty strings")
            if not isinstance(order, list) or set(order) != set(items or []) or len(order) != len(items or []):
                errors.append(f"option {label}.order must contain the same unique items as option {label}.items")
            if len(set(items or [])) != len(items or []):
                errors.append(f"option {label}.items must not contain duplicates")
            if not isinstance(option.get("cost"), (int, float)):
                errors.append(f"option {label}.cost must be numeric")
            if not isinstance(option.get("utility"), (int, float)):
                errors.append(f"option {label}.utility must be numeric")

    constraints = case.get("constraints")
    if not isinstance(constraints, list) or not constraints:
        errors.append("constraints must be a non-empty list")
    else:
        ids: List[str] = []
        for index, constraint in enumerate(constraints):
            if not isinstance(constraint, dict):
                errors.append(f"constraint {index} must be an object")
                continue
            cid = constraint.get("id")
            if not isinstance(cid, str) or not cid:
                errors.append(f"constraint {index} has an invalid id")
            else:
                ids.append(cid)
            if constraint.get("type") not in set(CONSTRAINT_TYPES):
                errors.append(f"constraint {cid or index} has an unsupported type")
            if constraint.get("severity", "hard") != "hard":
                errors.append(f"constraint {cid or index} must be hard")
        if len(ids) != len(set(ids)):
            errors.append("constraint ids must be unique within a case")

    provenance = case.get("provenance")
    if not isinstance(provenance, dict):
        errors.append("provenance must be an object")
    else:
        if provenance.get("source_type") not in EXTERNAL_SOURCE_TYPES:
            errors.append("provenance.source_type must be manual or application_derived")
        if not isinstance(provenance.get("author_id"), str) or not provenance.get("author_id", "").strip():
            errors.append("provenance.author_id must be recorded")
        if not isinstance(provenance.get("reviewer_id"), str) or not provenance.get("reviewer_id", "").strip():
            errors.append("provenance.reviewer_id must be recorded")
        if provenance.get("author_id") == provenance.get("reviewer_id") and provenance.get("author_id"):
            errors.append("author_id and reviewer_id must be distinct")
        if provenance.get("source_type") == "application_derived" and not str(provenance.get("source_reference", "")).strip():
            errors.append("application-derived cases require provenance.source_reference")

    adjudication = case.get("adjudication")
    if not isinstance(adjudication, dict):
        errors.append("adjudication must be an object")
    else:
        if adjudication.get("status") != "approved":
            errors.append("adjudication.status must be approved")
        expected = adjudication.get("expected_choice")
        valid = adjudication.get("valid_choices")
        if expected not in {*OPTION_LABELS, "NONE"}:
            errors.append("adjudication.expected_choice is invalid")
        if not isinstance(valid, list) or any(label not in OPTION_LABELS for label in valid):
            errors.append("adjudication.valid_choices must be a list containing only A-D labels")
        elif len(valid) != len(set(valid)):
            errors.append("adjudication.valid_choices must not contain duplicates")

    if errors:
        return errors

    try:
        oracle_expected, oracle_valid = reference_oracle(case)
    except Exception as exc:
        errors.append(f"reference oracle failed: {type(exc).__name__}: {exc}")
        return errors

    adjudication = case["adjudication"]
    if oracle_expected != adjudication["expected_choice"]:
        errors.append(
            f"adjudicated expected choice {adjudication['expected_choice']} disagrees with oracle {oracle_expected}"
        )
    if set(oracle_valid) != set(adjudication["valid_choices"]):
        errors.append(
            f"adjudicated valid choices {sorted(adjudication['valid_choices'])} disagree with oracle {sorted(oracle_valid)}"
        )

    verifier_valid = [label for label in OPTION_LABELS if verify_candidate(case, label).valid_choice]
    if verifier_valid != oracle_valid:
        errors.append(f"oracle/verifier disagreement: oracle={oracle_valid}, verifier={verifier_valid}")

    return errors


def audit_external_dataset(cases: Sequence[Dict[str, Any]], expected_count: int | None = 80) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []

    def add(name: str, passed: bool, details: Any) -> None:
        checks.append({"name": name, "passed": bool(passed), "details": details})

    case_errors: Dict[str, List[str]] = {}
    for index, case in enumerate(cases):
        errors = _case_errors(case)
        if errors:
            case_errors[str(case.get("case_id") or f"row-{index + 1}")] = errors
    add("case_schema_and_adjudication", not case_errors, case_errors)

    ids = [case.get("case_id") for case in cases]
    add("unique_case_ids", len(ids) == len(set(ids)), {"n": len(ids), "unique": len(set(ids))})

    if expected_count is not None:
        add("expected_case_count", len(cases) == expected_count, {"expected": expected_count, "actual": len(cases)})

    domain_counts = Counter(case.get("domain") for case in cases)
    if expected_count == 80:
        expected_domains = {domain: 20 for domain in sorted(EXTERNAL_DOMAINS)}
        add("target_domain_balance", dict(domain_counts) == expected_domains, dict(domain_counts))
    else:
        add("domain_coverage", set(domain_counts) == EXTERNAL_DOMAINS, dict(domain_counts))

    sat_unsat = Counter()
    for case in cases:
        adjudication = case.get("adjudication") or {}
        expected = adjudication.get("expected_choice")
        if expected in {*OPTION_LABELS, "NONE"}:
            sat_unsat["UNSAT" if expected == "NONE" else "SAT"] += 1
    if expected_count == 80:
        add("target_sat_unsat_balance", sat_unsat == Counter({"SAT": 40, "UNSAT": 40}), dict(sat_unsat))
    else:
        add("sat_unsat_coverage", set(sat_unsat) == {"SAT", "UNSAT"}, dict(sat_unsat))

    authors = {str((case.get("provenance") or {}).get("author_id")) for case in cases if (case.get("provenance") or {}).get("author_id")}
    reviewers = {str((case.get("provenance") or {}).get("reviewer_id")) for case in cases if (case.get("provenance") or {}).get("reviewer_id")}
    add("independent_contributor_coverage", len(authors | reviewers) >= 2, {
        "authors": sorted(authors),
        "reviewers": sorted(reviewers),
    })

    return {
        "dataset_version": EXTERNAL_DATASET_VERSION,
        "case_count": len(cases),
        "domain_counts": dict(domain_counts),
        "sat_unsat_counts": dict(sat_unsat),
        "checks": checks,
        "overall_pass": all(item["passed"] for item in checks),
    }


def prepare_external_cases(cases: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return run-ready external cases after case-level adjudication/oracle validation."""
    invalid = {
        str(case.get("case_id") or f"row-{idx + 1}"): errors
        for idx, case in enumerate(cases)
        if (errors := _case_errors(case))
    }
    if invalid:
        raise ValueError(f"External cases do not pass validation: {invalid}")
    prepared: List[Dict[str, Any]] = []
    for source in cases:
        case = dict(source)
        case["options"] = {label: dict(option) for label, option in source["options"].items()}
        for idx, label in enumerate(OPTION_LABELS, start=1):
            case["options"][label].setdefault("canonical_id", f"O{idx}")
        expected = source["adjudication"]["expected_choice"]
        case["is_intended_unsat"] = expected == "NONE"
        case = add_reference_oracle(case)
        prepared.append(case)
    return prepared
