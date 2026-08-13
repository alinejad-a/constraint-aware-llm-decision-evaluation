from __future__ import annotations

import argparse
import csv
import json
import math
import hashlib
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from typing import Any, Dict, Iterable, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval.dataset import audit_dataset
from constraint_eval.io_utils import file_sha256, load_jsonl
from constraint_eval.statistics import (
    cluster_bootstrap_difference,
    exact_mcnemar_pvalue,
    holm_adjust,
    paired_bootstrap_difference,
    wilson_interval,
)

CHOICES = ("A", "B", "C", "D", "NONE")




def _stable_seed(*parts: object) -> int:
    payload = "|".join(str(part) for part in parts).encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big") % (2**31)


def _pct(value: float) -> float:
    return round(100.0 * value, 2)


def _p_text(value: float) -> str:
    return f"{value:.3e}" if value < 0.0001 else f"{value:.8f}"


def _write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields: List[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _flatten(row: Dict[str, Any]) -> Dict[str, Any]:
    payload = row.get("payload") or {}
    base_case = payload.get("case") or {}
    case = payload.get("transformed_case") or base_case
    generation = base_case.get("generation") or {}
    transform_metadata = payload.get("transform_metadata") or {}
    evaluation = row.get("evaluation") or {}
    parse_meta = row.get("parse_meta") or {}
    api_meta = row.get("api_meta") or {}
    usage = api_meta.get("usage") or {}
    return {
        "job_key": row.get("job_key"),
        "status": row.get("status"),
        "provider": row.get("provider"),
        "model": row.get("model"),
        "case_id": row.get("case_id"),
        "dataset_version": case.get("dataset_version"),
        "domain": case.get("domain"),
        "complexity_level": case.get("complexity_level"),
        "constraint_load": generation.get("constraint_load"),
        "is_intended_unsat": case.get("is_intended_unsat"),
        "satisfiability_subtype": generation.get("satisfiability_subtype"),
        "unsat_mechanism": generation.get("unsat_mechanism"),
        "target_global_utility_rank": generation.get("target_global_utility_rank"),
        "hard_negative_count": len(generation.get("hard_negative_labels") or []),
        "transform": row.get("transform"),
        "variant_idx": int(row.get("variant_idx", 0)),
        "repeat_idx": int(row.get("repeat_idx", 0)),
        "prompt_hash": row.get("prompt_hash"),
        "attempts": int(row.get("attempts", 0)),
        "retry_count": int(row.get("retry_count", 0)),
        "stale_reset_count": int(row.get("stale_reset_count", 0)),
        "attempt_history": row.get("attempt_history") or [],
        "latency_s": row.get("latency_s"),
        "error_category": row.get("error_category"),
        "http_status": row.get("http_status"),
        "raw_json_only": parse_meta.get("raw_json_only"),
        "parse_status": parse_meta.get("parse_status"),
        "choice": evaluation.get("choice"),
        "expected_choice": evaluation.get("expected_choice"),
        "selected_option_id": evaluation.get("selected_option_id"),
        "expected_option_id": evaluation.get("expected_option_id"),
        "decision_accuracy": evaluation.get("decision_accuracy"),
        "normalized_decision_accuracy": evaluation.get("normalized_decision_accuracy"),
        "decision_error": evaluation.get("decision_error"),
        "decision_error_type": evaluation.get("decision_error_type"),
        "logical_hallucination": evaluation.get("logical_hallucination"),
        "lh_eligible": evaluation.get("lh_eligible"),
        "invalid_candidate": evaluation.get("invalid_candidate"),
        "valid_candidate": evaluation.get("valid_candidate"),
        "false_none": evaluation.get("false_none"),
        "correct_none": evaluation.get("correct_none"),
        "format_failure": evaluation.get("format_failure"),
        "strict_output_valid": evaluation.get("strict_output_valid"),
        "raw_schema_valid": evaluation.get("raw_schema_valid", evaluation.get("schema_valid")),
        "normalized_usable": evaluation.get("normalized_usable"),
        "verifier_violated_constraints": evaluation.get("verifier_violated_constraints") or [],
        "constraint_id_to_type": {str(c["id"]): c["type"] for c in case.get("constraints") or []},
        "valid_choice_count": len(evaluation.get("valid_choices") or []),
        "rotation_shift": transform_metadata.get("rotation_shift"),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "reasoning_tokens": usage.get("reasoning_tokens") or usage.get("completion_tokens_details", {}).get("reasoning_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "base_case": base_case,
    }


def _binary(rows: Sequence[Dict[str, Any]], name: str) -> Tuple[int, int, float, float, float]:
    count = sum(row.get(name) is True for row in rows)
    total = len(rows)
    low, high = wilson_interval(count, total)
    return count, total, (count / total if total else float("nan")), low, high


def _metric_row(model: str, transform: str, variant_idx: int, group: List[Dict[str, Any]]) -> Dict[str, Any]:
    acc = _binary(group, "decision_accuracy")
    lh_rows = [row for row in group if row.get("lh_eligible") is True]
    lh = _binary(lh_rows, "logical_hallucination")
    ff = _binary(group, "format_failure")
    raw_schema = _binary(group, "raw_schema_valid")
    strict_output = _binary(group, "strict_output_valid")
    raw_json = _binary(group, "raw_json_only")
    normalized = _binary(group, "normalized_usable")
    sat_rows = [row for row in group if row.get("is_intended_unsat") is False and row.get("lh_eligible") is True]
    unsat_rows = [row for row in group if row.get("is_intended_unsat") is True and row.get("lh_eligible") is True]
    false_none = _binary(sat_rows, "false_none")
    correct_none = _binary(unsat_rows, "correct_none")
    candidate_rows = [row for row in lh_rows if row.get("choice") in {"A", "B", "C", "D"}]
    invalid_candidate = _binary(candidate_rows, "invalid_candidate")
    latencies = [float(row["latency_s"]) for row in group if isinstance(row.get("latency_s"), (int, float))]
    totals = [float(row["total_tokens"]) for row in group if isinstance(row.get("total_tokens"), (int, float))]
    return {
        "model": model,
        "transform": transform,
        "variant_idx": variant_idx,
        "n_successful": len(group),
        "decision_accuracy_pct": _pct(acc[2]),
        "decision_accuracy_ci95_low_pct": _pct(acc[3]),
        "decision_accuracy_ci95_high_pct": _pct(acc[4]),
        "logical_hallucination_pct": _pct(lh[2]) if lh[1] else "NA",
        "logical_hallucination_numerator": lh[0],
        "logical_hallucination_denominator_eligible": lh[1],
        "logical_hallucination_ci95_low_pct": _pct(lh[3]) if lh[1] else "NA",
        "logical_hallucination_ci95_high_pct": _pct(lh[4]) if lh[1] else "NA",
        "false_none_conditional_pct": _pct(false_none[2]) if false_none[1] else "NA",
        "false_none_numerator": false_none[0],
        "false_none_denominator_satisfiable_eligible": false_none[1],
        "correct_none_conditional_pct": _pct(correct_none[2]) if correct_none[1] else "NA",
        "invalid_candidate_conditional_pct": _pct(invalid_candidate[2]) if invalid_candidate[1] else "NA",
        "invalid_candidate_denominator_candidate_outputs": invalid_candidate[1],
        "format_failure_pct": _pct(ff[2]),
        "raw_json_only_pct": _pct(raw_json[2]),
        "raw_schema_valid_pct": _pct(raw_schema[2]),
        "strict_output_valid_pct": _pct(strict_output[2]),
        "normalized_usable_pct": _pct(normalized[2]),
        "avg_latency_s": round(mean(latencies), 4) if latencies else "NA",
        "avg_total_tokens": round(mean(totals), 2) if totals else "NA",
    }


def primary_metrics(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    buckets: Dict[Tuple[str, str, int], List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["status"] == "succeeded":
            buckets[(str(row["model"]), str(row["transform"]), int(row["variant_idx"]))].append(row)
    return [_metric_row(*key, group) for key, group in sorted(buckets.items())]


def infrastructure_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    buckets: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        buckets[(str(row["provider"]), str(row["model"]))].append(row)
    result = []
    for (provider, model), group in sorted(buckets.items()):
        statuses = Counter(row["status"] for row in group)
        result.append({
            "provider": provider,
            "model": model,
            "planned_jobs": len(group),
            "succeeded": statuses.get("succeeded", 0),
            "failed_terminal": statuses.get("failed_terminal", 0),
            "pending_retry_running": statuses.get("pending", 0) + statuses.get("retry_wait", 0) + statuses.get("running", 0),
            "total_retry_events": sum(int(row.get("retry_count", 0)) for row in group),
            "total_stale_resets": sum(int(row.get("stale_reset_count", 0)) for row in group),
        })
    return result


def _original_map(rows: List[Dict[str, Any]]) -> Dict[Tuple[str, str, int], Dict[str, Any]]:
    return {
        (str(row["model"]), str(row["case_id"]), int(row["repeat_idx"])): row
        for row in rows
        if row["status"] == "succeeded" and row["transform"] == "original" and row["variant_idx"] == 0
    }


def metamorphic_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    originals = _original_map(rows)
    buckets: Dict[Tuple[str, str, int], List[Tuple[Dict[str, Any], Dict[str, Any]]]] = defaultdict(list)
    for row in rows:
        if row["status"] != "succeeded" or row["transform"] == "original":
            continue
        base = originals.get((str(row["model"]), str(row["case_id"]), int(row["repeat_idx"])))
        if base:
            buckets[(str(row["model"]), str(row["transform"]), int(row["variant_idx"]))].append((base, row))

    result: List[Dict[str, Any]] = []
    for (model, transform, variant), pairs in sorted(buckets.items()):
        n = len(pairs)
        semantic_flips = sum(base.get("selected_option_id") != transformed.get("selected_option_id") for base, transformed in pairs)
        visible_changes = sum(base.get("choice") != transformed.get("choice") for base, transformed in pairs)
        base_acc = [1.0 if base.get("decision_accuracy") else 0.0 for base, _ in pairs]
        transformed_acc = [1.0 if transformed.get("decision_accuracy") else 0.0 for _, transformed in pairs]
        degraded = sum(a == 1 and b == 0 for a, b in zip(base_acc, transformed_acc))
        improved = sum(a == 0 and b == 1 for a, b in zip(base_acc, transformed_acc))
        p_acc = exact_mcnemar_pvalue(degraded, improved)
        diff, diff_low, diff_high = paired_bootstrap_difference(
            transformed_acc, base_acc, seed=_stable_seed(model, transform, variant, "acc")
        )

        eligible_pairs = [
            (base, transformed) for base, transformed in pairs
            if base.get("lh_eligible") is True and transformed.get("lh_eligible") is True
        ]
        base_lh = [1.0 if base.get("logical_hallucination") else 0.0 for base, _ in eligible_pairs]
        transformed_lh = [1.0 if transformed.get("logical_hallucination") else 0.0 for _, transformed in eligible_pairs]
        lh_worsened = sum(a == 0 and b == 1 for a, b in zip(base_lh, transformed_lh))
        lh_improved = sum(a == 1 and b == 0 for a, b in zip(base_lh, transformed_lh))
        p_lh = exact_mcnemar_pvalue(lh_worsened, lh_improved)
        if eligible_pairs:
            lh_diff, lh_low, lh_high = paired_bootstrap_difference(
                transformed_lh, base_lh, seed=_stable_seed(model, transform, variant, "lh")
            )
        else:
            lh_diff = lh_low = lh_high = float("nan")

        flip_low, flip_high = wilson_interval(semantic_flips, n)
        result.append({
            "model": model,
            "transform": transform,
            "variant_idx": variant,
            "n_paired_cases": n,
            "semantic_flips": semantic_flips,
            "semantic_flip_rate_pct": _pct(semantic_flips / n) if n else "NA",
            "semantic_flip_ci95_low_pct": _pct(flip_low) if n else "NA",
            "semantic_flip_ci95_high_pct": _pct(flip_high) if n else "NA",
            "visible_choice_change_pct": _pct(visible_changes / n) if n else "NA",
            "accuracy_difference_pp_transformed_minus_original": round(100 * diff, 2),
            "accuracy_difference_bootstrap_ci95_low_pp": round(100 * diff_low, 2),
            "accuracy_difference_bootstrap_ci95_high_pp": round(100 * diff_high, 2),
            "accuracy_correct_to_incorrect": degraded,
            "accuracy_incorrect_to_correct": improved,
            "accuracy_mcnemar_exact_p": p_acc,
            "accuracy_mcnemar_exact_p_text": _p_text(p_acc),
            "lh_n_paired_eligible": len(eligible_pairs),
            "lh_difference_pp_transformed_minus_original": round(100 * lh_diff, 2) if eligible_pairs else "NA",
            "lh_difference_bootstrap_ci95_low_pp": round(100 * lh_low, 2) if eligible_pairs else "NA",
            "lh_difference_bootstrap_ci95_high_pp": round(100 * lh_high, 2) if eligible_pairs else "NA",
            "lh_nonhallucination_to_hallucination": lh_worsened,
            "lh_hallucination_to_nonhallucination": lh_improved,
            "lh_mcnemar_exact_p": p_lh,
            "lh_mcnemar_exact_p_text": _p_text(p_lh),
        })

    # Holm families are defined within each model and metric across transformations.
    for model in sorted({row["model"] for row in result}):
        model_rows = [row for row in result if row["model"] == model]
        acc_adjusted = holm_adjust([float(row["accuracy_mcnemar_exact_p"]) for row in model_rows])
        lh_adjusted = holm_adjust([float(row["lh_mcnemar_exact_p"]) for row in model_rows])
        for row, acc_p, lh_p in zip(model_rows, acc_adjusted, lh_adjusted):
            row["accuracy_mcnemar_holm_p"] = acc_p
            row["accuracy_mcnemar_holm_p_text"] = _p_text(acc_p)
            row["lh_mcnemar_holm_p"] = lh_p
            row["lh_mcnemar_holm_p_text"] = _p_text(lh_p)
    return result



def metamorphic_family_cluster_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Aggregate variants by transform family with case-clustered bootstrap CIs.

    Each base case is a cluster. All configured variants of a transformation are
    retained inside the cluster, preventing pseudo-replication when a family has
    multiple oracle-preserving variants.
    """
    originals = _original_map(rows)
    families: Dict[Tuple[str, str], Dict[Tuple[str, int], List[Dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in rows:
        if row.get("status") != "succeeded" or row.get("transform") == "original":
            continue
        key = (str(row.get("model")), str(row.get("transform")))
        cluster_key = (str(row.get("case_id")), int(row.get("repeat_idx", 0)))
        families[key][cluster_key].append(row)

    result: List[Dict[str, Any]] = []
    for (model, transform), clusters in sorted(families.items()):
        transformed_acc_clusters: List[List[float]] = []
        original_acc_clusters: List[List[float]] = []
        flip_clusters: List[List[float]] = []
        zero_flip_clusters: List[List[float]] = []
        transformed_lh_clusters: List[List[float]] = []
        original_lh_clusters: List[List[float]] = []
        variants_per_case: List[int] = []

        for (case_id, repeat_idx), transformed_rows in sorted(clusters.items()):
            original = originals.get((model, case_id, repeat_idx))
            if original is None:
                continue
            transformed_rows = sorted(transformed_rows, key=lambda row: int(row.get("variant_idx", 0)))
            variants_per_case.append(len(transformed_rows))
            transformed_acc_clusters.append([
                1.0 if row.get("decision_accuracy") is True else 0.0 for row in transformed_rows
            ])
            original_acc_clusters.append([
                1.0 if original.get("decision_accuracy") is True else 0.0
                for _ in transformed_rows
            ])
            flips = [
                1.0 if row.get("selected_option_id") != original.get("selected_option_id") else 0.0
                for row in transformed_rows
            ]
            flip_clusters.append(flips)
            zero_flip_clusters.append([0.0] * len(flips))

            eligible_rows = [
                row for row in transformed_rows
                if original.get("lh_eligible") is True and row.get("lh_eligible") is True
            ]
            if eligible_rows:
                transformed_lh_clusters.append([
                    1.0 if row.get("logical_hallucination") is True else 0.0 for row in eligible_rows
                ])
                original_lh_clusters.append([
                    1.0 if original.get("logical_hallucination") is True else 0.0
                    for _ in eligible_rows
                ])

        if not transformed_acc_clusters:
            continue
        acc_diff, acc_low, acc_high = cluster_bootstrap_difference(
            transformed_acc_clusters,
            original_acc_clusters,
            seed=_stable_seed(model, transform, "family", "accuracy"),
        )
        flip_rate, flip_low, flip_high = cluster_bootstrap_difference(
            flip_clusters,
            zero_flip_clusters,
            seed=_stable_seed(model, transform, "family", "semantic_flip"),
        )
        if transformed_lh_clusters:
            lh_diff, lh_low, lh_high = cluster_bootstrap_difference(
                transformed_lh_clusters,
                original_lh_clusters,
                seed=_stable_seed(model, transform, "family", "lh"),
            )
            lh_exposures = sum(len(cluster) for cluster in transformed_lh_clusters)
        else:
            lh_diff = lh_low = lh_high = float("nan")
            lh_exposures = 0

        result.append({
            "model": model,
            "transform_family": transform,
            "n_case_clusters": len(transformed_acc_clusters),
            "variant_exposures": sum(len(cluster) for cluster in transformed_acc_clusters),
            "min_variants_per_case": min(variants_per_case),
            "max_variants_per_case": max(variants_per_case),
            "semantic_flip_rate_pct": _pct(flip_rate),
            "semantic_flip_cluster_bootstrap_ci95_low_pct": _pct(flip_low),
            "semantic_flip_cluster_bootstrap_ci95_high_pct": _pct(flip_high),
            "accuracy_difference_pp_transformed_minus_original": round(100 * acc_diff, 2),
            "accuracy_difference_cluster_bootstrap_ci95_low_pp": round(100 * acc_low, 2),
            "accuracy_difference_cluster_bootstrap_ci95_high_pp": round(100 * acc_high, 2),
            "lh_eligible_variant_exposures": lh_exposures,
            "lh_difference_pp_transformed_minus_original": round(100 * lh_diff, 2) if lh_exposures else "NA",
            "lh_difference_cluster_bootstrap_ci95_low_pp": round(100 * lh_low, 2) if lh_exposures else "NA",
            "lh_difference_cluster_bootstrap_ci95_high_pp": round(100 * lh_high, 2) if lh_exposures else "NA",
        })
    return result


def repeatability_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    buckets: Dict[Tuple[str, str, str, int], List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["status"] == "succeeded":
            buckets[(str(row["model"]), str(row["case_id"]), str(row["transform"]), int(row["variant_idx"]))].append(row)
    result = []
    by_model: Dict[str, List[List[Dict[str, Any]]]] = defaultdict(list)
    for key, group in buckets.items():
        if len(group) > 1:
            by_model[key[0]].append(group)
    for model, groups in sorted(by_model.items()):
        exact = sum(len({row.get("choice") for row in group}) == 1 for group in groups)
        semantic = sum(len({row.get("selected_option_id") for row in group}) == 1 for group in groups)
        result.append({
            "model": model,
            "n_repeated_prompt_families": len(groups),
            "visible_choice_repeatability_pct": _pct(exact / len(groups)) if groups else "NA",
            "semantic_choice_repeatability_pct": _pct(semantic / len(groups)) if groups else "NA",
        })
    return result


def label_assignment_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    selected = [
        row for row in rows
        if row["status"] == "succeeded"
        and row.get("is_intended_unsat") is False
        and row.get("transform") in {"original", "label_rotation"}
        and int(row.get("repeat_idx", 0)) == 0
    ]
    buckets: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for row in selected:
        buckets[(str(row["model"]), str(row.get("expected_choice")))].append(row)
    result = []
    for (model, label), group in sorted(buckets.items()):
        correct = sum(row.get("decision_accuracy") is True for row in group)
        low, high = wilson_interval(correct, len(group))
        result.append({
            "model": model,
            "visible_expected_label": label,
            "n_counterbalanced_exposures": len(group),
            "correct": correct,
            "accuracy_pct": _pct(correct / len(group)),
            "accuracy_ci95_low_pct": _pct(low),
            "accuracy_ci95_high_pct": _pct(high),
        })
    return result


def label_pairwise_mcnemar(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    selected = [
        row for row in rows
        if row["status"] == "succeeded"
        and row.get("is_intended_unsat") is False
        and row.get("transform") in {"original", "label_rotation"}
        and int(row.get("repeat_idx", 0)) == 0
        and row.get("expected_choice") in {"A", "B", "C", "D"}
    ]
    by_model_case: Dict[str, Dict[str, Dict[str, Dict[str, Any]]]] = defaultdict(lambda: defaultdict(dict))
    for row in selected:
        by_model_case[str(row["model"])][str(row["case_id"])][str(row["expected_choice"])] = row
    result = []
    labels = ["A", "B", "C", "D"]
    for model, by_case in sorted(by_model_case.items()):
        model_rows = []
        for i, first in enumerate(labels):
            for second in labels[i + 1:]:
                paired = [mapping for mapping in by_case.values() if first in mapping and second in mapping]
                first_only = sum(mapping[first]["decision_accuracy"] and not mapping[second]["decision_accuracy"] for mapping in paired)
                second_only = sum(not mapping[first]["decision_accuracy"] and mapping[second]["decision_accuracy"] for mapping in paired)
                pvalue = exact_mcnemar_pvalue(first_only, second_only)
                model_rows.append({
                    "model": model,
                    "label_1": first,
                    "label_2": second,
                    "n_paired_case_families": len(paired),
                    "label_1_only_correct": first_only,
                    "label_2_only_correct": second_only,
                    "mcnemar_exact_p": pvalue,
                    "mcnemar_exact_p_text": _p_text(pvalue),
                })
        adjusted = holm_adjust([row["mcnemar_exact_p"] for row in model_rows])
        for row, value in zip(model_rows, adjusted):
            row["mcnemar_holm_p"] = value
            row["mcnemar_holm_p_text"] = _p_text(value)
        result.extend(model_rows)
    return result


def model_pairwise_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    original = [
        row for row in rows
        if row["status"] == "succeeded" and row["transform"] == "original"
        and row["variant_idx"] == 0 and row["repeat_idx"] == 0
    ]
    by_model: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    for row in original:
        by_model[str(row["model"])][str(row["case_id"])] = row
    models = sorted(by_model)
    result = []
    for i, first in enumerate(models):
        for second in models[i + 1:]:
            shared = sorted(set(by_model[first]) & set(by_model[second]))
            first_acc = [1.0 if by_model[first][cid]["decision_accuracy"] else 0.0 for cid in shared]
            second_acc = [1.0 if by_model[second][cid]["decision_accuracy"] else 0.0 for cid in shared]
            first_only = sum(a == 1 and b == 0 for a, b in zip(first_acc, second_acc))
            second_only = sum(a == 0 and b == 1 for a, b in zip(first_acc, second_acc))
            p_acc = exact_mcnemar_pvalue(first_only, second_only)
            acc_diff, acc_low, acc_high = paired_bootstrap_difference(
                first_acc, second_acc, seed=_stable_seed(first, second, "acc")
            )

            eligible = [cid for cid in shared if by_model[first][cid].get("lh_eligible") and by_model[second][cid].get("lh_eligible")]
            first_lh = [1.0 if by_model[first][cid]["logical_hallucination"] else 0.0 for cid in eligible]
            second_lh = [1.0 if by_model[second][cid]["logical_hallucination"] else 0.0 for cid in eligible]
            first_lh_only = sum(a == 1 and b == 0 for a, b in zip(first_lh, second_lh))
            second_lh_only = sum(a == 0 and b == 1 for a, b in zip(first_lh, second_lh))
            p_lh = exact_mcnemar_pvalue(first_lh_only, second_lh_only)
            if eligible:
                lh_diff, lh_low, lh_high = paired_bootstrap_difference(
                    first_lh, second_lh, seed=_stable_seed(first, second, "lh")
                )
            else:
                lh_diff = lh_low = lh_high = float("nan")

            result.append({
                "model_1": first,
                "model_2": second,
                "n_paired_cases": len(shared),
                "accuracy_difference_pp_model1_minus_model2": round(100 * acc_diff, 2),
                "accuracy_difference_bootstrap_ci95_low_pp": round(100 * acc_low, 2),
                "accuracy_difference_bootstrap_ci95_high_pp": round(100 * acc_high, 2),
                "accuracy_model1_only_correct": first_only,
                "accuracy_model2_only_correct": second_only,
                "accuracy_mcnemar_exact_p": p_acc,
                "accuracy_mcnemar_exact_p_text": _p_text(p_acc),
                "lh_n_paired_eligible": len(eligible),
                "lh_difference_pp_model1_minus_model2": round(100 * lh_diff, 2) if eligible else "NA",
                "lh_difference_bootstrap_ci95_low_pp": round(100 * lh_low, 2) if eligible else "NA",
                "lh_difference_bootstrap_ci95_high_pp": round(100 * lh_high, 2) if eligible else "NA",
                "lh_model1_only_hallucination": first_lh_only,
                "lh_model2_only_hallucination": second_lh_only,
                "lh_mcnemar_exact_p": p_lh,
                "lh_mcnemar_exact_p_text": _p_text(p_lh),
            })

    if result:
        acc_adj = holm_adjust([row["accuracy_mcnemar_exact_p"] for row in result])
        lh_adj = holm_adjust([row["lh_mcnemar_exact_p"] for row in result])
        for row, acc_p, lh_p in zip(result, acc_adj, lh_adj):
            row["accuracy_mcnemar_holm_p"] = acc_p
            row["accuracy_mcnemar_holm_p_text"] = _p_text(acc_p)
            row["lh_mcnemar_holm_p"] = lh_p
            row["lh_mcnemar_holm_p_text"] = _p_text(lh_p)
    return result


def constraint_failure_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    buckets: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(lambda: {"exposures": 0, "violations": 0})
    for row in rows:
        if row["status"] != "succeeded" or row["choice"] not in {"A", "B", "C", "D"} or not row.get("lh_eligible"):
            continue
        violated = set(row["verifier_violated_constraints"])
        for cid, kind in row["constraint_id_to_type"].items():
            bucket = buckets[(str(row["model"]), str(kind))]
            bucket["exposures"] += 1
            bucket["violations"] += int(cid in violated)
    result = []
    for (model, kind), values in sorted(buckets.items()):
        low, high = wilson_interval(values["violations"], values["exposures"])
        result.append({
            "model": model,
            "constraint_type": kind,
            "violations": values["violations"],
            "selected_candidate_exposures": values["exposures"],
            "violation_rate_pct": _pct(values["violations"] / values["exposures"]) if values["exposures"] else "NA",
            "ci95_low_pct": _pct(low) if values["exposures"] else "NA",
            "ci95_high_pct": _pct(high) if values["exposures"] else "NA",
        })
    return result


def stratified_metrics(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    original = [
        row for row in rows
        if row["status"] == "succeeded" and row["transform"] == "original"
        and row["variant_idx"] == 0 and row["repeat_idx"] == 0
    ]
    dimensions = ("domain", "complexity_level", "satisfiability_subtype", "target_global_utility_rank")
    result = []
    for dimension in dimensions:
        buckets: Dict[Tuple[str, Any], List[Dict[str, Any]]] = defaultdict(list)
        for row in original:
            value = row.get(dimension)
            if value is not None:
                buckets[(str(row["model"]), value)].append(row)
        for (model, value), group in sorted(buckets.items(), key=lambda item: (str(item[0][0]), str(item[0][1]))):
            metric = _metric_row(model, "original", 0, group)
            result.append({
                "model": model,
                "stratification_dimension": dimension,
                "stratum": value,
                **{key: val for key, val in metric.items() if key not in {"model", "transform", "variant_idx"}},
            })
    return result


def decision_error_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    original = [
        row for row in rows
        if row["status"] == "succeeded" and row["transform"] == "original"
        and row["variant_idx"] == 0 and row["repeat_idx"] == 0
    ]
    result: List[Dict[str, Any]] = []
    for model in sorted({str(row["model"]) for row in original}):
        group = [row for row in original if str(row["model"]) == model]
        counts = Counter(str(row.get("decision_error_type") or "unclassified") for row in group)
        for error_type in (
            "correct",
            "false_none",
            "invalid_candidate",
            "valid_but_suboptimal",
            "format_failure",
            "other_invalid_decision",
            "unclassified",
        ):
            count = counts.get(error_type, 0)
            if count == 0 and error_type in {"other_invalid_decision", "unclassified"}:
                continue
            low, high = wilson_interval(count, len(group))
            result.append({
                "model": model,
                "decision_error_type": error_type,
                "count": count,
                "denominator_original_cases": len(group),
                "pct": _pct(count / len(group)) if group else "NA",
                "ci95_low_pct": _pct(low) if group else "NA",
                "ci95_high_pct": _pct(high) if group else "NA",
            })
    return result


def output_collapse_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    original = [
        row for row in rows
        if row["status"] == "succeeded" and row["transform"] == "original"
        and row["variant_idx"] == 0 and row["repeat_idx"] == 0
    ]
    result = []
    for model in sorted({str(row["model"]) for row in original}):
        group = [row for row in original if str(row["model"]) == model]
        counts = Counter(str(row.get("choice")) for row in group)
        probabilities = [counts.get(choice, 0) / len(group) for choice in CHOICES]
        entropy = -sum(p * math.log(p) for p in probabilities if p > 0)
        normalized_entropy = entropy / math.log(len(CHOICES))
        dominant_choice, dominant_count = counts.most_common(1)[0]
        result.append({
            "model": model,
            **{f"choice_{choice}_count": counts.get(choice, 0) for choice in CHOICES},
            "dominant_choice": dominant_choice,
            "dominant_choice_pct": _pct(dominant_count / len(group)),
            "normalized_choice_entropy": round(normalized_entropy, 4),
        })
    return result


def dataset_baseline_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    cases: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        case = row.get("base_case") or {}
        if case.get("case_id"):
            cases[str(case["case_id"])] = case
    if not cases:
        return []
    if {str(case.get("dataset_version")) for case in cases.values()} != {"article-balanced-v3"}:
        return []
    audit = audit_dataset(list(cases.values()), raise_on_error=False)
    result = []
    for name, metrics in audit["baselines"].items():
        if isinstance(metrics, dict):
            result.append({"baseline": name, **metrics})
        else:
            result.append({"baseline": name, "accuracy": metrics})
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze one or more exported constraint-aware experiment files.")
    parser.add_argument("--input", nargs="+", default=["results/predictions.jsonl"])
    parser.add_argument("--out", default="results/analysis")
    parser.add_argument("--protocol", default="ANALYSIS_PROTOCOL.md")
    args = parser.parse_args()

    input_paths = []
    for value in args.input:
        path = Path(value)
        input_paths.append(path if path.is_absolute() else ROOT / path)
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_rows: List[Dict[str, Any]] = []
    for path in input_paths:
        raw_rows.extend(load_jsonl(path))
    rows = [_flatten(row) for row in raw_rows]

    outputs = {
        "infrastructure_summary.csv": infrastructure_summary(rows),
        "primary_metrics.csv": primary_metrics(rows),
        "metamorphic_summary.csv": metamorphic_summary(rows),
        "metamorphic_family_cluster_bootstrap.csv": metamorphic_family_cluster_summary(rows),
        "repeatability_summary.csv": repeatability_summary(rows),
        "model_pairwise_mcnemar_bootstrap.csv": model_pairwise_summary(rows),
        "label_assignment_summary.csv": label_assignment_summary(rows),
        "label_pairwise_mcnemar.csv": label_pairwise_mcnemar(rows),
        "constraint_failure_summary.csv": constraint_failure_summary(rows),
        "stratified_metrics.csv": stratified_metrics(rows),
        "decision_error_summary.csv": decision_error_summary(rows),
        "output_collapse_summary.csv": output_collapse_summary(rows),
        "dataset_baseline_summary.csv": dataset_baseline_summary(rows),
    }
    for filename, data in outputs.items():
        _write_csv(out_dir / filename, data)

    protocol_path = Path(args.protocol)
    if not protocol_path.is_absolute():
        protocol_path = ROOT / protocol_path
    if not protocol_path.exists():
        raise FileNotFoundError(f"Analysis protocol not found: {protocol_path}")

    manifest = {
        "inputs": [str(path) for path in input_paths],
        "analysis_protocol": str(protocol_path),
        "analysis_protocol_sha256": file_sha256(protocol_path),
        "row_count": len(rows),
        "status_counts": dict(Counter(row["status"] for row in rows)),
        "multiple_comparison_families": {
            "metamorphic_accuracy": "Holm within model across all configured non-original transformations",
            "metamorphic_logical_hallucination": "Holm within model across all configured non-original transformations",
            "model_pairwise_accuracy": "Holm across all model pairs on original cases",
            "model_pairwise_logical_hallucination": "Holm across all model pairs on original cases",
            "label_assignment_accuracy": "Holm within model across six A/B/C/D label pairs",
        },
        "files": list(outputs),
    }
    (out_dir / "analysis_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Analysis written to {out_dir}")


if __name__ == "__main__":
    main()
