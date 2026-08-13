from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

CANDIDATE_LABELS = ("A", "B", "C", "D")
VALID_CHOICES = set(CANDIDATE_LABELS) | {"NONE"}


@dataclass(frozen=True)
class VerificationResult:
    choice: str
    valid_choice: bool
    violated_constraint_ids: List[str]


def verify_candidate(case: Dict[str, Any], choice: str) -> VerificationResult:
    """Production verifier used to audit a selected candidate.

    This implementation is intentionally independent from oracle.py. The oracle
    must never call this function, so differential tests can detect common errors.
    """
    if choice not in CANDIDATE_LABELS:
        return VerificationResult(choice=choice, valid_choice=False, violated_constraint_ids=["INVALID_CHOICE"])

    option = (case.get("options") or {}).get(choice)
    if not isinstance(option, dict):
        return VerificationResult(choice=choice, valid_choice=False, violated_constraint_ids=["INVALID_CHOICE"])

    item_list = option.get("items") or []
    items = set(item_list)
    order = option.get("order") or item_list
    positions = {item: idx for idx, item in enumerate(order)}
    violations: List[str] = []

    for constraint in case.get("constraints") or []:
        cid = str(constraint.get("id"))
        ctype = constraint.get("type")
        violated = False

        if ctype == "BUDGET_LEQ":
            violated = float(option.get("cost", 0)) > float(constraint["budget"])
        elif ctype == "MUST_INCLUDE":
            violated = constraint["item"] not in items
        elif ctype == "MUST_EXCLUDE":
            violated = constraint["item"] in items
        elif ctype == "EXACT_COUNT":
            violated = len(items) != int(constraint["count"])
        elif ctype == "IF_CHOOSE_THEN_CHOOSE":
            violated = constraint["if_item"] in items and constraint["then_item"] not in items
        elif ctype == "ORDER_BEFORE":
            before = constraint["before_item"]
            after = constraint["after_item"]
            if before in items and after in items:
                violated = positions.get(before, 10**9) >= positions.get(after, -1)
        else:
            # Unknown hard constraints fail closed.
            violated = True

        if violated:
            violations.append(cid)

    return VerificationResult(choice=choice, valid_choice=not violations, violated_constraint_ids=sorted(violations))
