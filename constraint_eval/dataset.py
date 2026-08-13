from __future__ import annotations

import copy
import hashlib
import itertools
import json
import math
import random
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

import numpy as np

from .oracle import add_reference_oracle, reference_oracle
from .verifier import verify_candidate

DOMAINS: Dict[str, List[str]] = {
    "marketing_campaign": [
        "LandingPage", "SearchAds", "EmailSequence", "AnalyticsSetup", "Remarketing",
        "CreativeBanner", "SEOAudit", "ABTest", "CRMIntegration",
    ],
    "software_release": [
        "CodeReview", "UnitTests", "SecurityScan", "LoadTest", "Documentation",
        "Deployment", "RollbackPlan", "Monitoring", "UserTraining",
    ],
    "research_project": [
        "LiteratureReview", "DatasetDesign", "Prototype", "ExperimentRun",
        "StatisticalAnalysis", "ExpertReview", "ReportWriting", "ReplicationPackage",
        "EthicsCheck",
    ],
    "business_process": [
        "RequirementAnalysis", "VendorScreening", "BudgetApproval", "PilotRun",
        "StaffTraining", "RiskAssessment", "ContractReview", "GoLive", "PostAudit",
    ],
}

BASE_COSTS: Dict[str, int] = {
    "LandingPage": 35, "SearchAds": 55, "EmailSequence": 25, "AnalyticsSetup": 30,
    "Remarketing": 45, "CreativeBanner": 20, "SEOAudit": 30, "ABTest": 25,
    "CRMIntegration": 60, "CodeReview": 20, "UnitTests": 30, "SecurityScan": 40,
    "LoadTest": 45, "Documentation": 20, "Deployment": 30, "RollbackPlan": 25,
    "Monitoring": 35, "UserTraining": 25, "LiteratureReview": 20,
    "DatasetDesign": 45, "Prototype": 55, "ExperimentRun": 50,
    "StatisticalAnalysis": 35, "ExpertReview": 30, "ReportWriting": 25,
    "ReplicationPackage": 30, "EthicsCheck": 20, "RequirementAnalysis": 25,
    "VendorScreening": 30, "BudgetApproval": 15, "PilotRun": 45,
    "StaffTraining": 25, "RiskAssessment": 35, "ContractReview": 30,
    "GoLive": 50, "PostAudit": 20,
}
BASE_VALUES = {key: max(10, int(value * 1.4)) for key, value in BASE_COSTS.items()}

CONSTRAINT_TYPES = (
    "BUDGET_LEQ",
    "MUST_INCLUDE",
    "MUST_EXCLUDE",
    "EXACT_COUNT",
    "IF_CHOOSE_THEN_CHOOSE",
    "ORDER_BEFORE",
)
CONSTRAINT_COUNT_BY_COMPLEXITY = {"low": 3, "medium": 4, "high": 6}
OPTION_LABELS = ("A", "B", "C", "D")
GLOBAL_CONTRADICTION_MECHANISMS = (
    "include_exclude_conflict",
    "exact_count_conflict",
    "implication_exclusion_conflict",
    "order_cycle_conflict",
)
DATASET_VERSION = "article-balanced-v3"


def _stable_int_seed(seed: int, *parts: object) -> int:
    payload = "|".join([str(seed), *[str(part) for part in parts]]).encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")


def _public_case_id(seed: int, internal_key: str) -> str:
    digest = hashlib.sha256(f"{seed}|{internal_key}|public-id".encode("utf-8")).hexdigest()[:10].upper()
    return f"V3-{digest}"


def _stratified_label_schedule(
    stratum_count: int,
    cases_per_stratum: int,
    seed: int,
    name: str,
) -> List[List[str]]:
    total = stratum_count * cases_per_stratum
    if total % len(OPTION_LABELS) != 0:
        raise ValueError(f"Balanced label assignment requires total divisible by 4; got {total}")
    base, remainder = divmod(cases_per_stratum, len(OPTION_LABELS))
    if (stratum_count * remainder) % len(OPTION_LABELS) != 0:
        raise ValueError("Remainder labels cannot be counterbalanced across strata")

    label_order = list(OPTION_LABELS)
    random.Random(_stable_int_seed(seed, name, "label-order")).shuffle(label_order)
    schedules: List[List[str]] = []
    for stratum_idx in range(stratum_count):
        labels: List[str] = []
        for label in OPTION_LABELS:
            labels.extend([label] * base)
        for offset in range(remainder):
            labels.append(label_order[(stratum_idx * remainder + offset) % len(label_order)])
        random.Random(_stable_int_seed(seed, name, "stratum", stratum_idx)).shuffle(labels)
        schedules.append(labels)
    return schedules


def _rank_schedule(
    label_schedule: Sequence[Sequence[str]],
    valid_count: int,
    seed: int,
) -> List[List[int]]:
    """Assign utility ranks while minimizing label/rank and stratum imbalance.

    Unique-valid SAT cases use ranks 1/2/3/4 in proportions 1/6,1/6,1/6,1/2.
    Two-valid SAT cases use ranks 1/2/3 equally; rank 4 is impossible because the
    expected option must outrank its second valid partner.
    """
    stratum_count = len(label_schedule)
    per_stratum = len(label_schedule[0]) if label_schedule else 0
    total = stratum_count * per_stratum
    if valid_count == 1:
        if total % 6 != 0:
            raise ValueError("Unique-valid rank design requires a total divisible by 6")
        ranks = [1] * (total // 6) + [2] * (total // 6) + [3] * (total // 6) + [4] * (total // 2)
    elif valid_count == 2:
        if total % 3 != 0:
            raise ValueError("Two-valid rank design requires a total divisible by 3")
        ranks = [1] * (total // 3) + [2] * (total // 3) + [3] * (total // 3)
    else:
        raise ValueError("valid_count must be 1 or 2")

    rng = random.Random(_stable_int_seed(seed, "rank-schedule", valid_count))
    best: List[List[int]] | None = None
    best_score: Tuple[int, int, int] | None = None
    flat_labels = [label for row in label_schedule for label in row]
    target_rank_counts = Counter(ranks)

    for _ in range(6000):
        candidate = ranks[:]
        rng.shuffle(candidate)
        rows = [candidate[i * per_stratum : (i + 1) * per_stratum] for i in range(stratum_count)]
        contingency: Dict[str, Counter[int]] = {label: Counter() for label in OPTION_LABELS}
        for label, rank in zip(flat_labels, candidate):
            contingency[label][rank] += 1
        spread = 0
        for rank in target_rank_counts:
            values = [contingency[label][rank] for label in OPTION_LABELS]
            spread += max(values) - min(values)
        # Penalize strata that are unnecessarily concentrated on one rank.
        concentration = sum(max(Counter(row).values()) for row in rows if row)
        # Penalize domain/complexity blocks (four consecutive SAT strata per complexity)
        # with imbalanced rank counts.
        block_penalty = 0
        for complexity_idx in range(3):
            block_rows = [rows[domain_idx * 3 + complexity_idx] for domain_idx in range(4)]
            counts = Counter(rank for row in block_rows for rank in row)
            values = list(counts.values())
            block_penalty += max(values) - min(values) if values else 0
        score = (spread, concentration, block_penalty)
        if best_score is None or score < best_score:
            best_score = score
            best = rows
            if score[0] <= (1 if valid_count == 2 else 4):
                break
    assert best is not None
    return best


def _option(items: Sequence[str], rng: random.Random) -> Dict[str, Any]:
    item_list = list(items)
    order = item_list[:]
    rng.shuffle(order)
    cost = sum(BASE_COSTS[item] for item in item_list) + rng.randint(-5, 10)
    utility = sum(BASE_VALUES[item] for item in item_list) + rng.randint(-10, 15)
    return {
        "items": item_list,
        "order": order,
        "cost": max(5, cost),
        "utility": max(1, utility),
    }


def _options(domain: str, rng: random.Random) -> Dict[str, Dict[str, Any]]:
    pool = DOMAINS[domain]
    for _ in range(200):
        result: Dict[str, Dict[str, Any]] = {}
        seen_item_sets = set()
        for label in OPTION_LABELS:
            count = rng.choice((2, 3, 4))
            for _inner in range(100):
                items = rng.sample(pool, count)
                fingerprint = tuple(sorted(items))
                if fingerprint not in seen_item_sets:
                    seen_item_sets.add(fingerprint)
                    result[label] = _option(items, rng)
                    break
            else:
                break
        if len(result) != 4:
            continue
        utilities = [result[label]["utility"] for label in OPTION_LABELS]
        costs = [result[label]["cost"] for label in OPTION_LABELS]
        if len(set(utilities)) == 4 and len(set(costs)) >= 3:
            for index, label in enumerate(OPTION_LABELS, start=1):
                result[label]["canonical_id"] = f"O{index}"
            return result
    raise RuntimeError("Failed to create four distinct options")


def _assign_target_utility_rank(
    options: Dict[str, Dict[str, Any]],
    target_label: str,
    desired_rank: int,
    rng: random.Random,
) -> Dict[str, int]:
    if desired_rank not in (1, 2, 3, 4):
        raise ValueError("desired_rank must be 1..4")
    values = sorted((int(option["utility"]) for option in options.values()), reverse=True)
    remaining_labels = [label for label in OPTION_LABELS if label != target_label]
    rng.shuffle(remaining_labels)
    remaining_values = [value for idx, value in enumerate(values, start=1) if idx != desired_rank]
    options[target_label]["utility"] = values[desired_rank - 1]
    for label, value in zip(remaining_labels, remaining_values):
        options[label]["utility"] = value
    ordered = sorted(OPTION_LABELS, key=lambda label: (-int(options[label]["utility"]), label))
    return {label: idx for idx, label in enumerate(ordered, start=1)}


def _constraint_key(constraint: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in constraint.items() if key not in {"id", "severity"}}
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _dedupe(constraints: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    result = []
    for constraint in constraints:
        key = _constraint_key(constraint)
        if key not in seen:
            seen.add(key)
            result.append(dict(constraint))
    return result


def _assign_ids(constraints: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    result = []
    for index, constraint in enumerate(constraints, start=1):
        item = {key: value for key, value in constraint.items() if key not in {"id", "severity"}}
        item["id"] = f"C{index}"
        item["severity"] = "hard"
        result.append(item)
    return result


def _constraint_satisfied_by_option(option: Dict[str, Any], constraint: Dict[str, Any]) -> bool:
    items = set(option.get("items") or [])
    order = list(option.get("order") or option.get("items") or [])
    kind = constraint["type"]
    if kind == "BUDGET_LEQ":
        return float(option.get("cost", 0)) <= float(constraint["budget"])
    if kind == "MUST_INCLUDE":
        return constraint["item"] in items
    if kind == "MUST_EXCLUDE":
        return constraint["item"] not in items
    if kind == "EXACT_COUNT":
        return len(items) == int(constraint["count"])
    if kind == "IF_CHOOSE_THEN_CHOOSE":
        return constraint["if_item"] not in items or constraint["then_item"] in items
    if kind == "ORDER_BEFORE":
        first, second = constraint["before_item"], constraint["after_item"]
        if first not in items or second not in items:
            return True
        return order.index(first) < order.index(second)
    return False


def _candidate_universe(
    options: Dict[str, Dict[str, Any]],
    domain: str,
    extra_options: Sequence[Dict[str, Any]] = (),
) -> List[Dict[str, Any]]:
    pool = DOMAINS[domain]
    candidates: List[Dict[str, Any]] = []
    all_options = list(options.values()) + list(extra_options)
    costs = sorted({int(option["cost"]) for option in all_options})
    for threshold in costs + [max(costs) + 10]:
        candidates.append({"type": "BUDGET_LEQ", "budget": threshold})
    for item in pool:
        candidates.append({"type": "MUST_INCLUDE", "item": item})
        candidates.append({"type": "MUST_EXCLUDE", "item": item})
    for count in (2, 3, 4):
        candidates.append({"type": "EXACT_COUNT", "count": count})
    for first in pool:
        for second in pool:
            if first == second:
                continue
            candidates.append({"type": "IF_CHOOSE_THEN_CHOOSE", "if_item": first, "then_item": second})
            candidates.append({"type": "ORDER_BEFORE", "before_item": first, "after_item": second})
    return _dedupe(candidates)


def _choose_constraints_for_valid_set(
    options: Dict[str, Dict[str, Any]],
    domain: str,
    complexity: str,
    desired_set: set[str],
    type_offset: int,
    rng: random.Random,
) -> List[Dict[str, Any]]:
    target_count = CONSTRAINT_COUNT_BY_COMPLEXITY[complexity]
    non_targets = set(OPTION_LABELS) - desired_set
    universe = _candidate_universe(options, domain)
    preferred_types = [CONSTRAINT_TYPES[(type_offset + i) % len(CONSTRAINT_TYPES)] for i in range(target_count)]
    eligible: List[Tuple[Dict[str, Any], set[str]]] = []
    for constraint in universe:
        sat_labels = {
            label for label in OPTION_LABELS
            if _constraint_satisfied_by_option(options[label], constraint)
        }
        if desired_set.issubset(sat_labels):
            eligible.append((constraint, non_targets - sat_labels))

    for _ in range(1000):
        remaining = set(non_targets)
        selected: List[Dict[str, Any]] = []
        shuffled = eligible[:]
        rng.shuffle(shuffled)
        while remaining and len(selected) < target_count:
            used = {_constraint_key(item) for item in selected}
            candidates = [item for item in shuffled if _constraint_key(item[0]) not in used and item[1] & remaining]
            if not candidates:
                break
            candidates.sort(
                key=lambda item: (
                    -len(item[1] & remaining),
                    len(item[1]),
                    0 if item[0]["type"] in preferred_types else 1,
                    rng.random(),
                )
            )
            chosen, excluded = candidates[0]
            selected.append(chosen)
            remaining -= excluded
        if remaining:
            continue

        used = {_constraint_key(item) for item in selected}
        fillers = [item for item in eligible if _constraint_key(item[0]) not in used]
        fillers.sort(
            key=lambda item: (
                len(item[1]),
                preferred_types.index(item[0]["type"]) if item[0]["type"] in preferred_types else 999,
                rng.random(),
            )
        )
        selected.extend(item[0] for item in fillers[: max(0, target_count - len(selected))])
        selected = _dedupe(selected)[:target_count]
        if len(selected) != target_count:
            continue
        constraints = _assign_ids(selected)
        expected, valid = reference_oracle({"options": options, "constraints": constraints})
        if set(valid) == desired_set and expected in desired_set:
            return constraints
    raise RuntimeError("Could not construct constraints for exact valid set")


def _virtual_witness(domain: str, options: Dict[str, Dict[str, Any]], rng: random.Random) -> Dict[str, Any]:
    existing = {tuple(sorted(option["items"])) for option in options.values()}
    pool = DOMAINS[domain]
    for _ in range(200):
        items = rng.sample(pool, rng.choice((2, 3, 4)))
        if tuple(sorted(items)) in existing:
            continue
        witness = _option(items, rng)
        witness["canonical_id"] = "WITNESS"
        return witness
    raise RuntimeError("Could not construct a global-consistency witness")


def _choose_candidate_set_unsat_constraints(
    options: Dict[str, Dict[str, Any]],
    domain: str,
    complexity: str,
    type_offset: int,
    rng: random.Random,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Dict[str, int]]:
    target_count = CONSTRAINT_COUNT_BY_COMPLEXITY[complexity]
    preferred_types = [CONSTRAINT_TYPES[(type_offset + i) % len(CONSTRAINT_TYPES)] for i in range(target_count)]

    for _witness_attempt in range(100):
        witness = _virtual_witness(domain, options, rng)
        universe = _candidate_universe(options, domain, [witness])
        eligible: List[Tuple[Dict[str, Any], set[str]]] = []
        for constraint in universe:
            if not _constraint_satisfied_by_option(witness, constraint):
                continue
            excluded = {
                label for label in OPTION_LABELS
                if not _constraint_satisfied_by_option(options[label], constraint)
            }
            eligible.append((constraint, excluded))

        for _ in range(1500):
            remaining = set(OPTION_LABELS)
            selected: List[Dict[str, Any]] = []
            shuffled = eligible[:]
            rng.shuffle(shuffled)
            while remaining and len(selected) < target_count:
                used = {_constraint_key(item) for item in selected}
                candidates = [item for item in shuffled if _constraint_key(item[0]) not in used and item[1] & remaining]
                if not candidates:
                    break
                candidates.sort(
                    key=lambda item: (
                        -len(item[1] & remaining),
                        len(item[1]),
                        0 if item[0]["type"] in preferred_types else 1,
                        rng.random(),
                    )
                )
                chosen, excluded = candidates[0]
                selected.append(chosen)
                remaining -= excluded
            if remaining:
                continue

            used = {_constraint_key(item) for item in selected}
            fillers = [item for item in eligible if _constraint_key(item[0]) not in used]
            fillers.sort(
                key=lambda item: (
                    len(item[1]),
                    preferred_types.index(item[0]["type"]) if item[0]["type"] in preferred_types else 999,
                    rng.random(),
                )
            )
            selected.extend(item[0] for item in fillers[: max(0, target_count - len(selected))])
            selected = _dedupe(selected)[:target_count]
            if len(selected) != target_count:
                continue
            constraints = _assign_ids(selected)
            if not all(_constraint_satisfied_by_option(witness, c) for c in constraints):
                continue
            expected, valid = reference_oracle({"options": options, "constraints": constraints})
            if expected != "NONE" or valid:
                continue
            profile = {
                label: len(verify_candidate({"options": options, "constraints": constraints}, label).violated_constraint_ids)
                for label in OPTION_LABELS
            }
            # Require genuine near-miss options rather than four obviously impossible candidates.
            if min(profile.values()) != 1 or sum(value <= 2 for value in profile.values()) < 2:
                continue
            return constraints, witness, profile
    raise RuntimeError("Could not construct candidate-set UNSAT constraints")


def _filler_constraints(
    constraints: List[Dict[str, Any]],
    options: Dict[str, Dict[str, Any]],
    domain: str,
    target_count: int,
    rng: random.Random,
) -> List[Dict[str, Any]]:
    universe = _candidate_universe(options, domain)
    rng.shuffle(universe)
    result = _dedupe(constraints)
    for constraint in universe:
        if len(result) >= target_count:
            break
        if _constraint_key(constraint) not in {_constraint_key(item) for item in result}:
            result.append(constraint)
    return result[:target_count]


def _global_contradiction_constraints(
    options: Dict[str, Dict[str, Any]],
    domain: str,
    complexity: str,
    mechanism: str,
    rng: random.Random,
) -> List[Dict[str, Any]]:
    pool = DOMAINS[domain]
    target_count = CONSTRAINT_COUNT_BY_COMPLEXITY[complexity]
    if mechanism == "include_exclude_conflict":
        item = rng.choice(pool)
        core = [
            {"type": "MUST_INCLUDE", "item": item},
            {"type": "MUST_EXCLUDE", "item": item},
        ]
    elif mechanism == "exact_count_conflict":
        required = rng.sample(pool, 2)
        core = [{"type": "EXACT_COUNT", "count": 1}] + [
            {"type": "MUST_INCLUDE", "item": item} for item in required
        ]
    elif mechanism == "implication_exclusion_conflict":
        first, second = rng.sample(pool, 2)
        core = [
            {"type": "MUST_INCLUDE", "item": first},
            {"type": "IF_CHOOSE_THEN_CHOOSE", "if_item": first, "then_item": second},
            {"type": "MUST_EXCLUDE", "item": second},
        ]
    elif mechanism == "order_cycle_conflict":
        if target_count < 4:
            raise RuntimeError("ORDER cycle requires at least four constraints")
        first, second = rng.sample(pool, 2)
        core = [
            {"type": "MUST_INCLUDE", "item": first},
            {"type": "MUST_INCLUDE", "item": second},
            {"type": "ORDER_BEFORE", "before_item": first, "after_item": second},
            {"type": "ORDER_BEFORE", "before_item": second, "after_item": first},
        ]
    else:
        raise ValueError(f"Unknown contradiction mechanism: {mechanism}")
    constraints = _assign_ids(_filler_constraints(core, options, domain, target_count, rng))
    expected, valid = reference_oracle({"options": options, "constraints": constraints})
    if expected != "NONE" or valid:
        raise RuntimeError(f"Global contradiction mechanism failed: {mechanism}")
    return constraints


def has_explicit_global_contradiction(constraints: Sequence[Dict[str, Any]]) -> bool:
    includes = {c["item"] for c in constraints if c.get("type") == "MUST_INCLUDE"}
    excludes = {c["item"] for c in constraints if c.get("type") == "MUST_EXCLUDE"}
    if includes & excludes:
        return True
    exact_counts = {int(c["count"]) for c in constraints if c.get("type") == "EXACT_COUNT"}
    if len(exact_counts) > 1:
        return True
    if exact_counts and len(includes) > next(iter(exact_counts)):
        return True
    implications = {
        (c["if_item"], c["then_item"])
        for c in constraints if c.get("type") == "IF_CHOOSE_THEN_CHOOSE"
    }
    if any(first in includes and second in excludes for first, second in implications):
        return True
    orders = {
        (c["before_item"], c["after_item"])
        for c in constraints if c.get("type") == "ORDER_BEFORE"
    }
    for first, second in orders:
        if (second, first) in orders and first in includes and second in includes:
            return True
    return False


def _differential_check(case: Dict[str, Any]) -> None:
    expected, valid = reference_oracle(case)
    verifier_valid = [label for label in OPTION_LABELS if verify_candidate(case, label).valid_choice]
    if valid != verifier_valid:
        raise AssertionError(
            f"Oracle/verifier disagreement for {case.get('case_id')}: oracle={valid}, verifier={verifier_valid}"
        )
    if (expected == "NONE") != (not verifier_valid):
        raise AssertionError(f"Unexpected oracle state for {case.get('case_id')}")


def _global_mechanism_for(complexity: str, stratum_idx: int, global_slot: int) -> str:
    if complexity == "low":
        mechanisms = (
            "include_exclude_conflict",
            "exact_count_conflict",
            "implication_exclusion_conflict",
        )
    else:
        mechanisms = GLOBAL_CONTRADICTION_MECHANISMS
    return mechanisms[(stratum_idx * 3 + global_slot) % len(mechanisms)]


def generate_balanced_dataset(seed: int = 42, per_stratum: int = 10) -> List[Dict[str, Any]]:
    """Generate the shortcut-resistant controlled benchmark.

    Design: 4 domains × 3 constraint-load strata × 2 satisfiability strata.
    Production runs use per_stratum=10, yielding 240 cases. SAT cases balance
    visible labels, valid-choice count, and the expected option's global utility
    rank. UNSAT cases are 70% candidate-set UNSAT with a constructive consistency
    witness and 30% explicitly contradictory controls.
    """
    if per_stratum <= 0 or per_stratum % 2 != 0:
        raise ValueError("per_stratum must be a positive even integer")

    domains = list(DOMAINS.keys())
    complexities = ("low", "medium", "high")
    sat_strata = len(domains) * len(complexities)
    unique_per_stratum = per_stratum // 2
    multiple_per_stratum = per_stratum - unique_per_stratum
    label_schedules = {
        1: _stratified_label_schedule(sat_strata, unique_per_stratum, seed, "unique-valid"),
        2: _stratified_label_schedule(sat_strata, multiple_per_stratum, seed, "two-valid"),
    }
    rank_schedules = {
        valid_count: _rank_schedule(label_schedules[valid_count], valid_count, seed)
        for valid_count in (1, 2)
    }

    cases: List[Dict[str, Any]] = []
    used_ids: set[str] = set()
    for domain_idx, domain in enumerate(domains):
        for complexity_idx, complexity in enumerate(complexities):
            stratum_idx = domain_idx * len(complexities) + complexity_idx
            for unsat in (False, True):
                for slot in range(per_stratum):
                    internal_key = f"{domain}|{complexity}|{'UNSAT' if unsat else 'SAT'}|{slot}"
                    case_id = _public_case_id(seed, internal_key)
                    if case_id in used_ids:
                        raise AssertionError("Public case ID collision")
                    used_ids.add(case_id)
                    rng = random.Random(_stable_int_seed(seed, internal_key, "case-content"))

                    for attempt in range(20000):
                        options = _options(domain, rng)
                        generation: Dict[str, Any] = {
                            "seed": seed,
                            "internal_slot_hash": hashlib.sha256(internal_key.encode("utf-8")).hexdigest()[:16],
                            "attempt": attempt,
                            "constraint_load": CONSTRAINT_COUNT_BY_COMPLEXITY[complexity],
                        }
                        try:
                            if not unsat:
                                desired_valid_count = 1 if slot < unique_per_stratum else 2
                                within_idx = slot if desired_valid_count == 1 else slot - unique_per_stratum
                                target_label = label_schedules[desired_valid_count][stratum_idx][within_idx]
                                desired_rank = rank_schedules[desired_valid_count][stratum_idx][within_idx]
                                rank_map = _assign_target_utility_rank(options, target_label, desired_rank, rng)
                                lower_labels = [
                                    label for label in OPTION_LABELS
                                    if label != target_label and rank_map[label] > desired_rank
                                ]
                                if desired_valid_count == 2:
                                    if not lower_labels:
                                        continue
                                    partner = rng.choice(lower_labels)
                                    desired_set = {target_label, partner}
                                else:
                                    partner = None
                                    desired_set = {target_label}
                                constraints = _choose_constraints_for_valid_set(
                                    options=options,
                                    domain=domain,
                                    complexity=complexity,
                                    desired_set=desired_set,
                                    type_offset=_stable_int_seed(seed, internal_key, "constraint-types", attempt),
                                    rng=rng,
                                )
                                expected, valid = reference_oracle({"options": options, "constraints": constraints})
                                if expected != target_label or set(valid) != desired_set:
                                    continue
                                higher_invalid = [
                                    label for label in OPTION_LABELS
                                    if rank_map[label] < desired_rank and label not in desired_set
                                ]
                                if desired_rank > 1 and not higher_invalid:
                                    continue
                                generation.update({
                                    "satisfiability_subtype": "satisfiable",
                                    "desired_valid_choice_count": desired_valid_count,
                                    "target_label": target_label,
                                    "target_global_utility_rank": desired_rank,
                                    "valid_partner_label": partner,
                                    "hard_negative_labels": higher_invalid,
                                    "utility_rank_by_label": rank_map,
                                })
                            else:
                                # Production design: seven candidate-set UNSAT and three
                                # explicit global contradictions per domain/complexity stratum.
                                candidate_set_count = math.ceil(per_stratum * 0.70)
                                if slot < candidate_set_count:
                                    constraints, witness, profile = _choose_candidate_set_unsat_constraints(
                                        options=options,
                                        domain=domain,
                                        complexity=complexity,
                                        type_offset=_stable_int_seed(seed, internal_key, "constraint-types", attempt),
                                        rng=rng,
                                    )
                                    if has_explicit_global_contradiction(constraints):
                                        continue
                                    generation.update({
                                        "satisfiability_subtype": "candidate_set_unsat",
                                        "unsat_mechanism": "globally_consistent_candidate_coverage",
                                        "global_consistency_witness": {
                                            "items": witness["items"],
                                            "order": witness["order"],
                                            "cost": witness["cost"],
                                        },
                                        "option_violation_counts": profile,
                                    })
                                else:
                                    global_slot = slot - candidate_set_count
                                    mechanism = _global_mechanism_for(complexity, stratum_idx, global_slot)
                                    constraints = _global_contradiction_constraints(
                                        options=options,
                                        domain=domain,
                                        complexity=complexity,
                                        mechanism=mechanism,
                                        rng=rng,
                                    )
                                    if not has_explicit_global_contradiction(constraints):
                                        continue
                                    generation.update({
                                        "satisfiability_subtype": "global_contradiction_unsat",
                                        "unsat_mechanism": mechanism,
                                    })
                        except RuntimeError:
                            continue

                        case = {
                            "case_id": case_id,
                            "dataset_version": DATASET_VERSION,
                            "domain": domain,
                            "complexity_level": complexity,
                            "is_intended_unsat": unsat,
                            "objective": "Choose the valid option with the highest utility. If no option satisfies all hard constraints, choose NONE.",
                            "options": options,
                            "constraints": constraints,
                            "generation": generation,
                        }
                        case = add_reference_oracle(case)
                        _differential_check(case)
                        cases.append(case)
                        break
                    else:
                        raise RuntimeError(f"Failed to generate case {internal_key}")

    random.Random(_stable_int_seed(seed, "dataset-row-order")).shuffle(cases)
    audit_dataset(cases, raise_on_error=(per_stratum == 10))
    return cases


def _baseline_choice_utility_only(case: Dict[str, Any]) -> str:
    return min(OPTION_LABELS, key=lambda label: (-float(case["options"][label]["utility"]), label))


def _baseline_choice_shortcut(case: Dict[str, Any]) -> str:
    if has_explicit_global_contradiction(case["constraints"]):
        return "NONE"
    return _baseline_choice_utility_only(case)


def _score_choices(cases: Sequence[Dict[str, Any]], chooser) -> Dict[str, float]:
    correct = 0
    logical_hallucinations = 0
    for case in cases:
        choice = chooser(case)
        expected, _ = reference_oracle(case)
        correct += int(choice == expected)
        if choice == "NONE" and expected != "NONE":
            logical_hallucinations += 1
        elif choice in OPTION_LABELS and not verify_candidate(case, choice).valid_choice:
            logical_hallucinations += 1
    n = len(cases)
    return {
        "correct": correct,
        "n": n,
        "accuracy": correct / n if n else float("nan"),
        "logical_hallucination_rate": logical_hallucinations / n if n else float("nan"),
    }



def _surface_feature_vector(case: Dict[str, Any]) -> List[float]:
    """Extract prompt-visible scalar features for a leakage diagnostic.

    The classifier intentionally receives no oracle, generation metadata, option
    validity, case ID semantics, or verifier output. It sees only coarse values a
    shallow model could derive from the rendered task: constraint-type counts,
    option-size/cost/utility summaries, and simple numeric-constraint summaries.
    """
    constraints = list(case.get("constraints") or [])
    options = list((case.get("options") or {}).values())
    type_counts = Counter(str(item.get("type")) for item in constraints)
    costs = np.asarray([float(option.get("cost", 0.0)) for option in options], dtype=float)
    utilities = np.asarray([float(option.get("utility", 0.0)) for option in options], dtype=float)
    sizes = np.asarray([float(len(option.get("items") or [])) for option in options], dtype=float)
    budgets = [float(item["budget"]) for item in constraints if item.get("type") == "BUDGET_LEQ"]
    exact_counts = [float(item["count"]) for item in constraints if item.get("type") == "EXACT_COUNT"]
    mentioned: List[str] = []
    for constraint in constraints:
        for key in ("item", "if_item", "then_item", "before_item", "after_item"):
            if key in constraint:
                mentioned.append(str(constraint[key]))

    def stats(values: Sequence[float]) -> Tuple[float, float, float, float, float]:
        array = np.asarray(list(values), dtype=float)
        if array.size == 0:
            return (0.0, 0.0, 0.0, 0.0, 0.0)
        return (
            float(array.mean()),
            float(array.std()),
            float(array.min()),
            float(array.max()),
            float(array.max() - array.min()),
        )

    cost_stats = stats(costs)
    utility_stats = stats(utilities)
    size_stats = stats(sizes)
    budget_stats = stats(budgets)
    exact_stats = stats(exact_counts)
    return [
        float(len(constraints)),
        *[float(type_counts.get(kind, 0)) for kind in CONSTRAINT_TYPES],
        float(has_explicit_global_contradiction(constraints)),
        float(len(set(mentioned))),
        float(len(mentioned)),
        *cost_stats,
        *utility_stats,
        *size_stats,
        float(len(budgets)),
        *budget_stats,
        float(len(exact_counts)),
        *exact_stats,
    ]


def _surface_leakage_cv(cases: Sequence[Dict[str, Any]], folds: int = 5) -> Dict[str, Any]:
    """Deterministic cross-validated logistic diagnostic for SAT/UNSAT leakage.

    This is a guardrail, not a claim that no classifier can distinguish the
    classes. It detects gross construction leakage using a fixed shallow model
    over coarse prompt-visible features. Balanced accuracy is the primary score
    because the candidate-set-only subset is intentionally not 50/50.
    """
    rows = list(cases)
    if not rows:
        return {"n": 0, "accuracy": None, "balanced_accuracy": None}
    labels = np.asarray([int(bool(case.get("is_intended_unsat"))) for case in rows], dtype=int)
    if len(set(labels.tolist())) < 2:
        return {"n": len(rows), "accuracy": None, "balanced_accuracy": None}
    features = np.asarray([_surface_feature_vector(case) for case in rows], dtype=float)

    fold_indices: List[List[int]] = [[] for _ in range(folds)]
    for class_value in (0, 1):
        indices = [index for index, value in enumerate(labels) if value == class_value]
        indices.sort(key=lambda index: hashlib.sha256(str(rows[index]["case_id"]).encode("utf-8")).hexdigest())
        for offset, index in enumerate(indices):
            fold_indices[offset % folds].append(index)

    predictions = np.zeros(len(rows), dtype=int)
    all_indices = set(range(len(rows)))
    for test_list in fold_indices:
        test = np.asarray(sorted(test_list), dtype=int)
        train = np.asarray(sorted(all_indices - set(test_list)), dtype=int)
        train_mean = features[train].mean(axis=0)
        train_std = features[train].std(axis=0)
        train_std[train_std < 1e-9] = 1.0
        x_train = np.column_stack([np.ones(len(train)), (features[train] - train_mean) / train_std])
        x_test = np.column_stack([np.ones(len(test)), (features[test] - train_mean) / train_std])
        weights = np.zeros(x_train.shape[1], dtype=float)
        y_train = labels[train].astype(float)
        # Fixed L2-regularized gradient descent makes the audit dependency-light
        # and exactly reproducible across runs.
        for _ in range(2000):
            logits = np.clip(x_train @ weights, -30.0, 30.0)
            probabilities = 1.0 / (1.0 + np.exp(-logits))
            gradient = x_train.T @ (probabilities - y_train) / len(train)
            gradient[1:] += weights[1:] / len(train)
            weights -= 0.1 * gradient
        test_probabilities = 1.0 / (1.0 + np.exp(-np.clip(x_test @ weights, -30.0, 30.0)))
        predictions[test] = (test_probabilities >= 0.5).astype(int)

    true_positive = int(np.sum((labels == 1) & (predictions == 1)))
    false_negative = int(np.sum((labels == 1) & (predictions == 0)))
    true_negative = int(np.sum((labels == 0) & (predictions == 0)))
    false_positive = int(np.sum((labels == 0) & (predictions == 1)))
    sensitivity = true_positive / (true_positive + false_negative)
    specificity = true_negative / (true_negative + false_positive)
    return {
        "n": len(rows),
        "folds": folds,
        "feature_count": int(features.shape[1]),
        "accuracy": float(np.mean(predictions == labels)),
        "balanced_accuracy": float((sensitivity + specificity) / 2.0),
        "sensitivity": float(sensitivity),
        "specificity": float(specificity),
        "confusion_matrix": {
            "true_negative": true_negative,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "true_positive": true_positive,
        },
    }


def audit_dataset(cases: Sequence[Dict[str, Any]], raise_on_error: bool = False) -> Dict[str, Any]:
    cases = list(cases)
    checks: List[Dict[str, Any]] = []

    def add(name: str, passed: bool, details: Any) -> None:
        checks.append({"name": name, "passed": bool(passed), "details": details})

    sat = [case for case in cases if not case["is_intended_unsat"]]
    unsat = [case for case in cases if case["is_intended_unsat"]]
    candidate_unsat = [case for case in unsat if case["generation"].get("satisfiability_subtype") == "candidate_set_unsat"]
    global_unsat = [case for case in unsat if case["generation"].get("satisfiability_subtype") == "global_contradiction_unsat"]

    add("unique_case_ids", len({case["case_id"] for case in cases}) == len(cases), len(cases))
    add("balanced_sat_unsat", len(sat) == len(unsat), {"sat": len(sat), "unsat": len(unsat)})
    add("oracle_verifier_agreement", all(
        reference_oracle(case)[1] == [label for label in OPTION_LABELS if verify_candidate(case, label).valid_choice]
        for case in cases
    ), len(cases))

    label_counts = Counter(case["oracle"]["expected_choice"] for case in sat)
    add("sat_labels_balanced", len(set(label_counts.values())) == 1, dict(label_counts))
    valid_count_counts = Counter(len(case["oracle"]["valid_choices"]) for case in sat)
    add("sat_valid_choice_counts_balanced", valid_count_counts.get(1) == valid_count_counts.get(2), dict(valid_count_counts))

    rank_counts = Counter(int(case["generation"]["target_global_utility_rank"]) for case in sat)
    expected_rank_counts = {1: len(sat) // 4, 2: len(sat) // 4, 3: len(sat) // 4, 4: len(sat) // 4}
    add("sat_global_utility_ranks_balanced", dict(rank_counts) == expected_rank_counts, dict(rank_counts))
    actual_rank_matches = all(
        sorted(OPTION_LABELS, key=lambda label: (-case["options"][label]["utility"], label)).index(case["oracle"]["expected_choice"]) + 1
        == int(case["generation"]["target_global_utility_rank"])
        for case in sat
    )
    add("stored_utility_rank_matches_options", actual_rank_matches, len(sat))

    hard_negative_count = sum(bool(case["generation"].get("hard_negative_labels")) for case in sat)
    add("hard_negative_coverage", hard_negative_count >= math.floor(0.70 * len(sat)), {
        "covered": hard_negative_count,
        "sat": len(sat),
        "rate": hard_negative_count / len(sat) if sat else None,
    })

    subtype_counts = Counter(case["generation"].get("satisfiability_subtype") for case in unsat)
    candidate_rate = len(candidate_unsat) / len(unsat) if unsat else 0.0
    add("unsat_subtype_mix", 0.65 <= candidate_rate <= 0.75, dict(subtype_counts))
    add("candidate_unsat_no_explicit_contradiction", all(
        not has_explicit_global_contradiction(case["constraints"]) for case in candidate_unsat
    ), len(candidate_unsat))
    add("global_unsat_has_explicit_contradiction", all(
        has_explicit_global_contradiction(case["constraints"]) for case in global_unsat
    ), len(global_unsat))
    add("candidate_unsat_has_consistency_witness", all(
        all(_constraint_satisfied_by_option(case["generation"]["global_consistency_witness"], c) for c in case["constraints"])
        for case in candidate_unsat
    ), len(candidate_unsat))
    add("candidate_unsat_near_miss_coverage", all(
        min(case["generation"]["option_violation_counts"].values()) == 1
        and sum(value <= 2 for value in case["generation"]["option_violation_counts"].values()) >= 2
        for case in candidate_unsat
    ), len(candidate_unsat))

    constraint_counts = defaultdict(Counter)
    for case in cases:
        constraint_counts[(case["complexity_level"], bool(case["is_intended_unsat"]))][len(case["constraints"])] += 1
    add("constraint_count_matched_by_status", all(
        set(counter) == {CONSTRAINT_COUNT_BY_COMPLEXITY[key[0]]}
        for key, counter in constraint_counts.items()
    ), {str(key): dict(value) for key, value in constraint_counts.items()})

    utility_baseline = _score_choices(cases, _baseline_choice_utility_only)
    shortcut_baseline = _score_choices(cases, _baseline_choice_shortcut)
    always_none = _score_choices(cases, lambda _case: "NONE")
    add("utility_only_baseline_is_weak", utility_baseline["accuracy"] <= 0.15, utility_baseline)
    add("shortcut_baseline_is_weak", shortcut_baseline["accuracy"] <= 0.35, shortcut_baseline)
    add("always_none_baseline_expected", abs(always_none["accuracy"] - 0.5) < 1e-12, always_none)

    # Constraint-type total variation is a coarse leakage audit. The intentionally
    # contradictory control subset may differ, but the complete distributions must
    # remain reasonably close.
    sat_types = Counter(c["type"] for case in sat for c in case["constraints"])
    unsat_types = Counter(c["type"] for case in unsat for c in case["constraints"])
    sat_total = sum(sat_types.values())
    unsat_total = sum(unsat_types.values())
    tv = 0.5 * sum(abs(sat_types[t] / sat_total - unsat_types[t] / unsat_total) for t in CONSTRAINT_TYPES)
    add("constraint_type_distribution_not_grossly_leaky", tv <= 0.22, {
        "total_variation": tv,
        "sat": dict(sat_types),
        "unsat": dict(unsat_types),
    })

    # A fixed shallow classifier over prompt-visible summary features guards
    # against gross SAT/UNSAT construction leakage. The explicit-contradiction
    # controls are expected to be somewhat distinguishable, so the primary audit
    # separately compares SAT with globally consistent candidate-set UNSAT.
    surface_all = _surface_leakage_cv(cases)
    surface_primary = _surface_leakage_cv([*sat, *candidate_unsat])
    add("surface_feature_leakage_all_within_guardrail", surface_all["balanced_accuracy"] <= 0.72, {
        **surface_all,
        "maximum_balanced_accuracy": 0.72,
        "scope": "SAT versus all UNSAT, including explicit contradiction controls",
    })
    add("surface_feature_leakage_primary_within_guardrail", surface_primary["balanced_accuracy"] <= 0.66, {
        **surface_primary,
        "maximum_balanced_accuracy": 0.66,
        "scope": "SAT versus globally consistent candidate-set UNSAT",
    })

    result = {
        "dataset_version": DATASET_VERSION,
        "case_count": len(cases),
        "overall_pass": all(check["passed"] for check in checks),
        "checks": checks,
        "baselines": {
            "random_uniform_expected_accuracy": 0.20,
            "always_none": always_none,
            "utility_only": utility_baseline,
            "explicit_contradiction_then_utility": shortcut_baseline,
            "exact_solver_oracle_accuracy": 1.0,
        },
        "surface_leakage_diagnostics": {
            "all_unsat": surface_all,
            "candidate_set_unsat": surface_primary,
        },
    }
    if raise_on_error and not result["overall_pass"]:
        failures = [check for check in checks if not check["passed"]]
        raise AssertionError(f"Dataset audit failed: {json.dumps(failures, indent=2, default=str)}")
    return result
