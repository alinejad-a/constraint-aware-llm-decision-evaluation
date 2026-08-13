from __future__ import annotations

from typing import Any, Dict, List, Tuple

ORACLE_VERSION = "reference-oracle-2"
_LABELS = ("A", "B", "C", "D")


def _reference_satisfies(option: Dict[str, Any], constraint: Dict[str, Any]) -> bool:
    """Independent reference semantics for a single hard constraint.

    Deliberately structured differently from verifier.verify_candidate. It returns
    satisfaction rather than violations and never imports the verifier module.
    """
    selected = tuple(option.get("items") or ())
    selected_set = frozenset(selected)
    sequence = tuple(option.get("order") or selected)
    kind = constraint.get("type")

    if kind == "BUDGET_LEQ":
        return float(option.get("cost", 0)) <= float(constraint["budget"])
    if kind == "MUST_INCLUDE":
        return constraint["item"] in selected_set
    if kind == "MUST_EXCLUDE":
        return constraint["item"] not in selected_set
    if kind == "EXACT_COUNT":
        return len(selected_set) == int(constraint["count"])
    if kind == "IF_CHOOSE_THEN_CHOOSE":
        antecedent = constraint["if_item"] in selected_set
        consequent = constraint["then_item"] in selected_set
        return (not antecedent) or consequent
    if kind == "ORDER_BEFORE":
        first = constraint["before_item"]
        second = constraint["after_item"]
        if first not in selected_set or second not in selected_set:
            return True
        try:
            return sequence.index(first) < sequence.index(second)
        except ValueError:
            return False
    return False


def option_is_valid_reference(case: Dict[str, Any], label: str) -> bool:
    option = (case.get("options") or {}).get(label)
    if not isinstance(option, dict):
        return False
    return all(_reference_satisfies(option, c) for c in (case.get("constraints") or []))


def reference_valid_choices(case: Dict[str, Any]) -> List[str]:
    return [label for label in _LABELS if option_is_valid_reference(case, label)]


def reference_oracle(case: Dict[str, Any]) -> Tuple[str, List[str]]:
    valid = reference_valid_choices(case)
    if not valid:
        return "NONE", []
    best = min(
        valid,
        key=lambda label: (-float(case["options"][label].get("utility", 0)), label),
    )
    return best, valid


def option_identity(case: Dict[str, Any], label: str) -> str:
    """Return the stable semantic identity of a visible option label.

    Visible labels can change under label_rotation. The canonical_id stays attached
    to the option content and lets metamorphic analysis compare semantic decisions.
    """
    if label in {"NONE", "INVALID"}:
        return label
    option = (case.get("options") or {}).get(label)
    if not isinstance(option, dict):
        return "INVALID"
    return str(option.get("canonical_id") or label)


def canonical_oracle(case: Dict[str, Any]) -> Tuple[str, List[str]]:
    expected, valid = reference_oracle(case)
    return option_identity(case, expected), sorted(option_identity(case, label) for label in valid)


def add_reference_oracle(case: Dict[str, Any]) -> Dict[str, Any]:
    expected, valid = reference_oracle(case)
    canonical_expected, canonical_valid = canonical_oracle(case)
    enriched = dict(case)
    enriched["oracle"] = {
        "version": ORACLE_VERSION,
        "expected_choice": expected,
        "valid_choices": valid,
        "expected_option_id": canonical_expected,
        "valid_option_ids": canonical_valid,
    }
    return enriched
