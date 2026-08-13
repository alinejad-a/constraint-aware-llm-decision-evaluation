#!/usr/bin/env python3
"""Cluster-aware sensitivity analysis for the Alpha 8 external evaluation.

The external dataset contains SAT/UNSAT pairs (``pair_id``) and reuses ten
logical templates across four software-engineering domains.  This script keeps
the original case-level point estimates but resamples and tests at two defensible
cluster levels:

* ``pair``: 40 SAT/UNSAT scenario pairs (two cases per cluster)
* ``template``: 10 cross-domain logical templates (eight cases per cluster)

No model is called and no prediction is changed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stable_seed(seed: int, *parts: object) -> int:
    value = "|".join([str(seed), *(str(part) for part in parts)]).encode()
    return int.from_bytes(hashlib.sha256(value).digest()[:8], "big") % (2**32)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON in {path}:{line_no}: {exc}") from exc
    return rows


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields: list[str] = []
    for row in rows:
        for field in row:
            if field not in fields:
                fields.append(field)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def percentile_interval(values: np.ndarray) -> tuple[float, float]:
    low, high = np.quantile(values, [0.025, 0.975])
    return float(low), float(high)


def cluster_bootstrap_mean(
    values_by_cluster: Sequence[np.ndarray], iterations: int, seed: int
) -> tuple[float, float, float]:
    if not values_by_cluster:
        return math.nan, math.nan, math.nan
    estimate = float(np.concatenate(values_by_cluster).mean())
    cluster_sums = np.asarray([values.sum() for values in values_by_cluster], dtype=float)
    cluster_counts = np.asarray([len(values) for values in values_by_cluster], dtype=float)
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, len(values_by_cluster), size=(iterations, len(values_by_cluster)))
    samples = cluster_sums[indices].sum(axis=1) / cluster_counts[indices].sum(axis=1)
    low, high = percentile_interval(samples)
    return estimate, low, high


def cluster_bootstrap_difference(
    first_by_cluster: Sequence[np.ndarray],
    second_by_cluster: Sequence[np.ndarray],
    iterations: int,
    seed: int,
) -> tuple[float, float, float]:
    if len(first_by_cluster) != len(second_by_cluster) or not first_by_cluster:
        return math.nan, math.nan, math.nan
    diff_by_cluster = [first - second for first, second in zip(first_by_cluster, second_by_cluster)]
    return cluster_bootstrap_mean(diff_by_cluster, iterations, seed)


def cluster_sign_flip_pvalue(
    differences_by_cluster: Sequence[np.ndarray], iterations: int, seed: int
) -> tuple[float, str, int]:
    """Two-sided randomization test that flips the model labels by cluster."""
    cluster_means = np.asarray([values.mean() for values in differences_by_cluster], dtype=float)
    observed = abs(float(cluster_means.mean()))
    n = len(cluster_means)
    if observed == 0.0:
        return 1.0, "exact" if n <= 20 else "monte_carlo", 2**n if n <= 20 else iterations
    tolerance = 1e-12
    if n <= 20:
        signs = np.asarray(list(itertools.product((-1.0, 1.0), repeat=n)), dtype=float)
        stats = np.abs(signs @ cluster_means / n)
        return float(np.mean(stats >= observed - tolerance)), "exact", len(stats)
    rng = np.random.default_rng(seed)
    extreme = 0
    completed = 0
    chunk = 10_000
    while completed < iterations:
        size = min(chunk, iterations - completed)
        signs = rng.integers(0, 2, size=(size, n), dtype=np.int8) * 2 - 1
        stats = np.abs(signs @ cluster_means / n)
        extreme += int(np.sum(stats >= observed - tolerance))
        completed += size
    return (extreme + 1) / (iterations + 1), "monte_carlo", iterations


def holm_adjust(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda index: values[index])
    adjusted = [1.0] * len(values)
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, (len(values) - rank) * values[index]))
        adjusted[index] = running
    return adjusted


def template_id(pair_id: str) -> str:
    match = re.fullmatch(r"[A-Z]+-(\d+)", pair_id)
    if not match:
        raise ValueError(f"Unexpected pair_id: {pair_id}")
    return f"TPL-{int(match.group(1)):02d}"


def validate_dataset(cases: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    by_case: dict[str, dict[str, Any]] = {}
    membership: list[dict[str, Any]] = []
    for case in cases:
        case_id = str(case["case_id"])
        if case_id in by_case:
            raise ValueError(f"Duplicate case_id: {case_id}")
        pair_id = str(case["curator_metadata"]["pair_id"])
        tpl = template_id(pair_id)
        by_case[case_id] = case
        membership.append(
            {
                "case_id": case_id,
                "pair_id": pair_id,
                "template_id": tpl,
                "domain": case["domain"],
                "intended_status": case["curator_metadata"]["intended_status"],
                "complexity_level": case["complexity_level"],
                "constraint_type_sequence": "|".join(c["type"] for c in case["constraints"]),
            }
        )

    pair_counts = Counter(row["pair_id"] for row in membership)
    if len(cases) != 80 or len(pair_counts) != 40 or set(pair_counts.values()) != {2}:
        raise ValueError(f"Expected 80 cases in 40 two-case pairs; got {len(cases)} cases and {dict(pair_counts)}")
    template_counts = Counter(row["template_id"] for row in membership)
    if len(template_counts) != 10 or set(template_counts.values()) != {8}:
        raise ValueError(f"Expected 10 eight-case templates; got {dict(template_counts)}")
    for pair_id in pair_counts:
        statuses = {row["intended_status"] for row in membership if row["pair_id"] == pair_id}
        if statuses != {"SAT", "UNSAT"}:
            raise ValueError(f"Pair {pair_id} does not contain one SAT and one UNSAT case")
    for tpl in template_counts:
        rows = [row for row in membership if row["template_id"] == tpl]
        if len({row["domain"] for row in rows}) != 4:
            raise ValueError(f"Template {tpl} does not span four domains")
        for status in ("SAT", "UNSAT"):
            sequences = {row["constraint_type_sequence"] for row in rows if row["intended_status"] == status}
            if len(sequences) != 1:
                raise ValueError(f"Template {tpl}/{status} lacks a shared constraint structure: {sequences}")
    return by_case, sorted(membership, key=lambda row: row["case_id"])


def load_predictions(
    paths: Sequence[Path], cases: dict[str, dict[str, Any]]
) -> tuple[dict[str, dict[str, dict[str, Any]]], list[dict[str, Any]]]:
    by_model: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    input_summary: list[dict[str, Any]] = []
    for path in paths:
        raw = load_jsonl(path)
        accepted = []
        for row in raw:
            if not (
                row.get("status") == "succeeded"
                and row.get("transform") == "original"
                and int(row.get("variant_idx", 0)) == 0
                and int(row.get("repeat_idx", 0)) == 0
            ):
                continue
            case_id = str(row["case_id"])
            if case_id not in cases:
                raise ValueError(f"Prediction contains unknown case_id {case_id}: {path}")
            model = str(row["model"])
            if case_id in by_model[model]:
                raise ValueError(f"Duplicate original prediction for {model}/{case_id}")
            evaluation = row.get("evaluation") or {}
            accepted.append(row)
            by_model[model][case_id] = {
                "accuracy": float(evaluation.get("decision_accuracy") is True),
                "lh": float(evaluation.get("logical_hallucination") is True),
                "lh_eligible": evaluation.get("lh_eligible") is True,
            }
        input_summary.append(
            {
                "file": path.name,
                "sha256": sha256(path),
                "raw_rows": len(raw),
                "accepted_original_rows": len(accepted),
                "models": sorted({str(row["model"]) for row in accepted}),
            }
        )
    if len(by_model) != 7:
        raise ValueError(f"Expected seven models, found {sorted(by_model)}")
    expected_cases = set(cases)
    for model, predictions in by_model.items():
        if set(predictions) != expected_cases:
            missing = sorted(expected_cases - set(predictions))
            extra = sorted(set(predictions) - expected_cases)
            raise ValueError(f"Incomplete predictions for {model}: missing={missing}, extra={extra}")
    return by_model, input_summary


def cluster_values(
    predictions: dict[str, dict[str, Any]],
    membership: list[dict[str, Any]],
    scheme: str,
    metric: str,
) -> tuple[list[str], list[np.ndarray]]:
    cluster_field = "pair_id" if scheme == "pair" else "template_id"
    grouped: dict[str, list[float]] = defaultdict(list)
    for row in membership:
        value = predictions[row["case_id"]]
        if metric == "lh" and not value["lh_eligible"]:
            continue
        grouped[row[cluster_field]].append(float(value[metric]))
    ids = sorted(grouped)
    return ids, [np.asarray(grouped[cluster_id], dtype=float) for cluster_id in ids]


def analyze(
    by_model: dict[str, dict[str, dict[str, Any]]],
    membership: list[dict[str, Any]],
    bootstrap_iterations: int,
    permutation_iterations: int,
    seed: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    metric_rows: list[dict[str, Any]] = []
    pairwise_rows: list[dict[str, Any]] = []
    models = sorted(by_model)
    for scheme in ("pair", "template"):
        for metric in ("accuracy", "lh"):
            clustered: dict[str, tuple[list[str], list[np.ndarray]]] = {}
            for model in models:
                ids, values = cluster_values(by_model[model], membership, scheme, metric)
                clustered[model] = (ids, values)
                estimate, low, high = cluster_bootstrap_mean(
                    values,
                    bootstrap_iterations,
                    stable_seed(seed, scheme, metric, model, "mean"),
                )
                all_identical = bool(np.all(np.concatenate(values) == np.concatenate(values)[0]))
                zero_event_upper = (
                    100.0 * (1.0 - 0.05 ** (1.0 / len(ids)))
                    if estimate == 0.0
                    else "NA"
                )
                metric_rows.append(
                    {
                        "cluster_scheme": scheme,
                        "metric": metric,
                        "model": model,
                        "n_clusters": len(ids),
                        "n_observations": sum(len(value) for value in values),
                        "estimate_pct": round(100 * estimate, 3),
                        "cluster_bootstrap_ci95_low_pct": round(100 * low, 3),
                        "cluster_bootstrap_ci95_high_pct": round(100 * high, 3),
                        "all_observations_identical": all_identical,
                        "zero_event_cluster_upper95_pct": (
                            round(zero_event_upper, 3) if isinstance(zero_event_upper, float) else zero_event_upper
                        ),
                        "bootstrap_iterations": bootstrap_iterations,
                    }
                )
            family_start = len(pairwise_rows)
            for model_1, model_2 in itertools.combinations(models, 2):
                ids_1, values_1 = clustered[model_1]
                ids_2, values_2 = clustered[model_2]
                if ids_1 != ids_2:
                    raise ValueError(f"Cluster mismatch for {model_1} and {model_2}")
                estimate, low, high = cluster_bootstrap_difference(
                    values_1,
                    values_2,
                    bootstrap_iterations,
                    stable_seed(seed, scheme, metric, model_1, model_2, "difference"),
                )
                differences = [first - second for first, second in zip(values_1, values_2)]
                pvalue, p_method, p_draws = cluster_sign_flip_pvalue(
                    differences,
                    permutation_iterations,
                    stable_seed(seed, scheme, metric, model_1, model_2, "sign_flip"),
                )
                pairwise_rows.append(
                    {
                        "cluster_scheme": scheme,
                        "metric": metric,
                        "model_1": model_1,
                        "model_2": model_2,
                        "n_clusters": len(ids_1),
                        "n_paired_observations": sum(len(value) for value in values_1),
                        "difference_pp_model1_minus_model2": round(100 * estimate, 3),
                        "cluster_bootstrap_ci95_low_pp": round(100 * low, 3),
                        "cluster_bootstrap_ci95_high_pp": round(100 * high, 3),
                        "cluster_sign_flip_p": pvalue,
                        "cluster_sign_flip_method": p_method,
                        "cluster_sign_flip_draws": p_draws,
                    }
                )
            family = pairwise_rows[family_start:]
            adjusted = holm_adjust([row["cluster_sign_flip_p"] for row in family])
            for row, value in zip(family, adjusted):
                row["cluster_sign_flip_holm_p"] = value
                row["significant_holm_0_05"] = value < 0.05
    return metric_rows, pairwise_rows


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--input", required=True, nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--bootstrap-iterations", type=int, default=20_000)
    parser.add_argument("--permutation-iterations", type=int, default=100_000)
    parser.add_argument("--seed", type=int, default=20260813)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    cases, membership = validate_dataset(load_jsonl(args.dataset))
    predictions, input_summary = load_predictions(args.input, cases)
    metric_rows, pairwise_rows = analyze(
        predictions,
        membership,
        args.bootstrap_iterations,
        args.permutation_iterations,
        args.seed,
    )
    write_csv(args.out / "external_cluster_membership.csv", membership)
    write_csv(args.out / "external_clustered_model_metrics.csv", metric_rows)
    write_csv(args.out / "external_clustered_pairwise_comparisons.csv", pairwise_rows)
    manifest = {
        "analysis": "Alpha 8 external cluster-aware sensitivity analysis",
        "estimand": "Case-level mean with whole clusters resampled",
        "cluster_schemes": {
            "pair": "40 SAT/UNSAT pair_id clusters; 2 cases per cluster",
            "template": "10 cross-domain logical-template clusters; 8 cases per cluster",
        },
        "boundary_note": (
            "A nonparametric bootstrap is degenerate when every observed outcome is zero. "
            "For such rows, zero_event_cluster_upper95_pct reports the conservative exact "
            "upper bound for observing at least one event in an effective cluster. It is not "
            "a case-level binomial confidence bound."
        ),
        "dataset": {
            "file": args.dataset.name,
            "sha256": sha256(args.dataset),
            "case_count": len(cases),
        },
        "inputs": input_summary,
        "model_count": len(predictions),
        "models": sorted(predictions),
        "bootstrap_iterations": args.bootstrap_iterations,
        "permutation_iterations": args.permutation_iterations,
        "seed": args.seed,
        "multiple_comparison_correction": "Holm separately within each cluster-scheme/metric family of 21 model pairs",
        "files": [
            "external_cluster_membership.csv",
            "external_clustered_model_metrics.csv",
            "external_clustered_pairwise_comparisons.csv",
        ],
    }
    (args.out / "external_clustered_analysis_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote cluster-aware external analysis to {args.out}")


if __name__ == "__main__":
    main()
