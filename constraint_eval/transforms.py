from __future__ import annotations

import copy
import hashlib
import itertools
import random
from dataclasses import dataclass
from typing import Any, Dict, List

from .oracle import add_reference_oracle, canonical_oracle, reference_oracle


@dataclass(frozen=True)
class TransformResult:
    case: Dict[str, Any]
    option_order: List[str]
    metadata: Dict[str, Any]


def stable_variant_seed(base_seed: int, case_id: str, transform: str, variant_idx: int) -> int:
    key = f"{base_seed}|{case_id}|{transform}|variant={variant_idx}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(key).digest()[:8], "big")


def _select_nonidentity_permutation(values: List[Any], seed: int, variant_idx: int) -> List[Any]:
    identity = tuple(values)
    candidates = [perm for perm in itertools.permutations(values) if perm != identity]
    if not candidates:
        raise ValueError("A non-identity permutation requires at least two values")
    rng = random.Random(seed)
    rng.shuffle(candidates)
    return list(candidates[variant_idx % len(candidates)])


def _apply_label_rotation(case: Dict[str, Any], variant_idx: int) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Rotate visible labels while keeping each option's canonical identity fixed.

    Variants 0, 1, and 2 correspond to cyclic shifts by 1, 2, and 3 positions.
    Across original + three rotations, every option content is exposed under every
    visible label exactly once.
    """
    if variant_idx not in (0, 1, 2):
        raise ValueError("label_rotation supports exactly three variants: 0, 1, 2")
    labels = ["A", "B", "C", "D"]
    shift = variant_idx + 1
    original_to_new = {
        old: labels[(index + shift) % len(labels)]
        for index, old in enumerate(labels)
    }
    new_to_original = {new: old for old, new in original_to_new.items()}
    transformed = copy.deepcopy(case)
    transformed["options"] = {
        new_label: copy.deepcopy(case["options"][old_label])
        for new_label, old_label in new_to_original.items()
    }
    metadata = {
        "rotation_shift": shift,
        "original_to_new_label": original_to_new,
        "new_to_original_label": new_to_original,
    }
    return transformed, metadata


def apply_transform(case: Dict[str, Any], transform: str, variant_idx: int, base_seed: int) -> TransformResult:
    transformed = copy.deepcopy(case)
    option_order = ["A", "B", "C", "D"]
    seed = stable_variant_seed(base_seed, str(case["case_id"]), transform, variant_idx)
    metadata: Dict[str, Any] = {"variant_seed": seed, "variant_idx": variant_idx}

    if transform == "original":
        if variant_idx != 0:
            raise ValueError("original supports only variant_idx=0")
    elif transform == "constraint_order":
        ids = [c["id"] for c in transformed["constraints"]]
        permutation_seed = stable_variant_seed(base_seed, str(case["case_id"]), transform, 0)
        reordered_ids = _select_nonidentity_permutation(ids, permutation_seed, variant_idx)
        by_id = {c["id"]: c for c in transformed["constraints"]}
        transformed["constraints"] = [by_id[cid] for cid in reordered_ids]
        metadata["constraint_order"] = reordered_ids
    elif transform == "option_order":
        permutation_seed = stable_variant_seed(base_seed, str(case["case_id"]), transform, 0)
        option_order = _select_nonidentity_permutation(option_order, permutation_seed, variant_idx)
        metadata["option_order"] = option_order
    elif transform == "label_rotation":
        transformed, rotation_metadata = _apply_label_rotation(case, variant_idx)
        metadata.update(rotation_metadata)
    elif transform == "irrelevant_context":
        notes = [
            "Administrative note: the project identifier is archived for bookkeeping and is unrelated to the decision.",
            "Formatting note: the following options were exported from a test harness; this does not add a constraint.",
            "Context note: a reviewer will inspect the final JSON later; this fact must not affect the selected option.",
        ]
        transformed["irrelevant_note"] = notes[variant_idx % len(notes)]
        metadata["irrelevant_note_id"] = variant_idx % len(notes)
    elif transform == "numeric_format":
        metadata["numeric_style"] = "decimal" if variant_idx % 2 == 0 else "grouped"
    elif transform == "constraint_paraphrase":
        metadata["constraint_style"] = "paraphrase_b" if variant_idx % 2 == 0 else "paraphrase_c"
    else:
        raise ValueError(f"Unknown transform: {transform}")

    before_visible = reference_oracle(case)
    after_visible = reference_oracle(transformed)
    before_canonical = canonical_oracle(case)
    after_canonical = canonical_oracle(transformed)

    if before_canonical != after_canonical:
        raise AssertionError(
            f"Semantic oracle changed under transform {transform} variant {variant_idx} "
            f"for case {case['case_id']}: {before_canonical} -> {after_canonical}"
        )
    if transform != "label_rotation" and before_visible != after_visible:
        raise AssertionError(
            f"Visible oracle changed under transform {transform} variant {variant_idx} "
            f"for case {case['case_id']}: {before_visible} -> {after_visible}"
        )

    transformed = add_reference_oracle(transformed)
    metadata["base_expected_choice"] = before_visible[0]
    metadata["transformed_expected_choice"] = after_visible[0]
    metadata["expected_option_id"] = before_canonical[0]
    return TransformResult(case=transformed, option_order=option_order, metadata=metadata)
