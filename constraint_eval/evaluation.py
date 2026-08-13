from __future__ import annotations

from typing import Any, Dict, Optional

from .oracle import option_identity, reference_oracle
from .parsing import normalize_response
from .verifier import CANDIDATE_LABELS, verify_candidate


def evaluate_model_output(case: Dict[str, Any], parsed: Optional[Dict[str, Any]], parse_meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    expected, valid_choices = reference_oracle(case)
    valid_constraint_ids = [str(c["id"]) for c in case.get("constraints") or []]
    normalized = normalize_response(parsed, valid_constraint_ids)
    choice = normalized["choice"]

    verifier_result = verify_candidate(case, choice) if choice in CANDIDATE_LABELS else None
    invalid_candidate = bool(verifier_result and not verifier_result.valid_choice)
    valid_candidate = bool(verifier_result and verifier_result.valid_choice)
    false_none = choice == "NONE" and expected != "NONE"
    correct_none = choice == "NONE" and expected == "NONE"

    # Primary metrics use strict raw-schema validity. Normalized values remain
    # diagnostics and cannot convert malformed output into a successful decision.
    raw_json_only = True if parse_meta is None else bool(parse_meta.get("raw_json_only"))
    strict_output_valid = bool(normalized["raw_schema_valid"] and raw_json_only)
    format_failure = not strict_output_valid
    lh_eligible = bool(strict_output_valid and choice in (set(CANDIDATE_LABELS) | {"NONE"}))
    normalized_decision_accuracy = choice == expected
    decision_accuracy = bool(lh_eligible and normalized_decision_accuracy)

    if not lh_eligible:
        logical_hallucination = None
    else:
        logical_hallucination = bool(invalid_candidate or false_none)

    if verifier_result is None:
        violation_ids = []
        violation_count = None
    else:
        violation_ids = verifier_result.violated_constraint_ids
        violation_count = len(violation_ids)

    if format_failure:
        decision_error_type = "format_failure"
    elif decision_accuracy:
        decision_error_type = "correct"
    elif false_none:
        decision_error_type = "false_none"
    elif invalid_candidate:
        decision_error_type = "invalid_candidate"
    elif valid_candidate:
        decision_error_type = "valid_but_suboptimal"
    else:
        decision_error_type = "other_invalid_decision"

    selected_option_id = option_identity(case, choice)
    expected_option_id = option_identity(case, expected)
    valid_option_ids = [option_identity(case, label) for label in valid_choices]

    return {
        **normalized,
        "expected_choice": expected,
        "valid_choices": valid_choices,
        "selected_option_id": selected_option_id,
        "expected_option_id": expected_option_id,
        "valid_option_ids": valid_option_ids,
        "decision_accuracy": decision_accuracy,
        "normalized_decision_accuracy": normalized_decision_accuracy,
        "decision_error": not decision_accuracy,
        "decision_error_type": decision_error_type,
        "valid_candidate": valid_candidate,
        "invalid_candidate": invalid_candidate,
        "false_none": false_none,
        "correct_none": correct_none,
        "format_failure": format_failure,
        "strict_output_valid": strict_output_valid,
        "lh_eligible": lh_eligible,
        "logical_hallucination": logical_hallucination,
        "verifier_violated_constraints": violation_ids,
        "violation_count": violation_count,
    }
