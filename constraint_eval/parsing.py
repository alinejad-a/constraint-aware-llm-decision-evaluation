from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from jsonschema import Draft202012Validator

from .verifier import VALID_CHOICES

_EXPECTED_KEYS = {"choice"}


def parse_response(text: Any) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """Parse a response while distinguishing strict raw JSON from recovery."""
    meta = {
        "parse_status": "response_not_text",
        "raw_json_only": False,
        "used_recovery": False,
    }
    if not isinstance(text, str):
        return None, meta

    stripped = text.strip()
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            meta.update(parse_status="ok", raw_json_only=True, used_recovery=False)
            return parsed, meta
    except json.JSONDecodeError:
        pass

    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(stripped[start : end + 1])
            if isinstance(parsed, dict):
                meta.update(parse_status="ok_recovered", raw_json_only=False, used_recovery=True)
                return parsed, meta
        except json.JSONDecodeError:
            pass

    meta["parse_status"] = "json_parse_error"
    return None, meta


def _case_schema(valid_constraint_ids: List[str] | None = None) -> Dict[str, Any]:
    # valid_constraint_ids is retained in the signature because callers already
    # pass case-specific constraint identifiers; the primary response is choice-only.
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
            "choice": {"type": "string", "enum": ["A", "B", "C", "D", "NONE"]},
        },
        "required": ["choice"],
        "additionalProperties": False,
    }


def _schema_errors(parsed: Optional[Dict[str, Any]], valid_constraint_ids: List[str] | None = None) -> List[str]:
    if parsed is None:
        return ["not_json_object"]
    validator = Draft202012Validator(_case_schema(valid_constraint_ids))
    errors = []
    for error in sorted(validator.iter_errors(parsed), key=lambda item: list(item.absolute_path)):
        path = ".".join(str(part) for part in error.absolute_path) or "$"
        errors.append(f"{path}: {error.message}")
    return errors


def normalize_response(parsed: Optional[Dict[str, Any]], valid_constraint_ids: List[str] | None = None) -> Dict[str, Any]:
    """Return strict choice-only schema status and a normalized diagnostic view."""
    raw_errors = _schema_errors(parsed, valid_constraint_ids)
    raw_schema_valid = not raw_errors
    normalization_errors: List[str] = []

    if parsed is None:
        return {
            "choice": "INVALID",
            "raw_schema_valid": False,
            "schema_valid": False,
            "schema_errors": raw_errors,
            "normalized_usable": False,
            "normalization_errors": ["not_json"],
        }

    if set(parsed.keys()) != _EXPECTED_KEYS:
        normalization_errors.append("unexpected_or_missing_keys")

    raw_choice = parsed.get("choice")
    choice = raw_choice.strip().upper() if isinstance(raw_choice, str) else "INVALID"
    if not isinstance(raw_choice, str):
        normalization_errors.append("choice_missing_or_not_string")
    elif choice not in VALID_CHOICES:
        normalization_errors.append("choice_out_of_range")
        choice = "INVALID"

    normalized_usable = choice in VALID_CHOICES

    return {
        "choice": choice,
        "raw_schema_valid": raw_schema_valid,
        "schema_valid": raw_schema_valid,
        "schema_errors": raw_errors,
        "normalized_usable": normalized_usable,
        "normalization_errors": normalization_errors,
    }
