#!/usr/bin/env python3
"""Post hoc supplement to the external (transfer) analysis.

Added after the Alpha 8 study freeze; exploratory. It reports three things the
clustered analysis does not state explicitly:

1. the binding/non-binding constraint structure of the external cases (a stated
   constraint is *binding* when at least one of the four displayed options
   violates it), for comparison with the controlled benchmark;
2. per cluster scheme and outcome, how many of the 21 pairwise comparisons are
   Holm-significant, how many bootstrap intervals exclude zero, and the smallest
   Holm-adjusted p-value the cluster sign-flip test can attain;
3. for the 10-template scheme, the sign pattern of the per-template differences
   behind every pairwise comparison. With ten clusters the exact two-sided
   sign-flip p-value cannot fall below 2/2**10, so after Holm correction over 21
   pairs a comparison is significant only when all ten template differences are
   non-zero and share one sign.

No model is called and no prediction is changed. Inputs are the frozen external
dataset, the archived external outputs, and the existing clustered-analysis
files.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval.verifier import CANDIDATE_LABELS, verify_candidate  # noqa: E402

LEVELS = ("low", "medium", "high")
METRICS = (("accuracy", "decision_accuracy"), ("lh", "logical_hallucination"))
FAMILY_SIZE = 21


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    """Write UTF-8 CSV with LF line endings (matches the repository's .gitattributes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        if not rows:
            return
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def structure(cases: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    case_rows = []
    for case in cases:
        violated = {label: set(verify_candidate(case, label).violated_constraint_ids) for label in CANDIDATE_LABELS}
        counts = [sum(str(c["id"]) in violated[label] for label in CANDIDATE_LABELS) for c in case["constraints"]]
        case_rows.append({
            "case_id": case["case_id"],
            "domain": case["domain"],
            "complexity_level": case["complexity_level"],
            "stated_constraints": len(counts),
            "binding_constraints": sum(count > 0 for count in counts),
            "nonbinding_constraints": sum(count == 0 for count in counts),
            "max_violations_by_one_option": max(len(ids) for ids in violated.values()),
        })
    summary = []
    stated = sum(row["stated_constraints"] for row in case_rows)
    binding = sum(row["binding_constraints"] for row in case_rows)
    summary.append({"level": "all", "quantity": "cases", "value": len(case_rows)})
    summary.append({"level": "all", "quantity": "stated_constraints", "value": stated})
    summary.append({"level": "all", "quantity": "binding_constraints", "value": binding})
    summary.append({"level": "all", "quantity": "binding_pct", "value": round(100.0 * binding / stated, 2)})
    for count in sorted({row["binding_constraints"] for row in case_rows}):
        summary.append({
            "level": "all", "quantity": f"cases_with_{count}_binding",
            "value": sum(row["binding_constraints"] == count for row in case_rows),
        })
    for count in sorted({row["max_violations_by_one_option"] for row in case_rows}):
        summary.append({
            "level": "all", "quantity": f"cases_where_an_option_violates_up_to_{count}",
            "value": sum(row["max_violations_by_one_option"] == count for row in case_rows),
        })
    for level in LEVELS:
        group = [row for row in case_rows if row["complexity_level"] == level]
        summary.append({"level": level, "quantity": "cases", "value": len(group)})
        summary.append({
            "level": level, "quantity": "stated_constraints_per_case",
            "value": "/".join(str(v) for v in sorted({row["stated_constraints"] for row in group})),
        })
        summary.append({
            "level": level, "quantity": "mean_binding_constraints",
            "value": round(sum(row["binding_constraints"] for row in group) / len(group), 2),
        })
    return case_rows, summary


def test_summary(pairwise: list[dict[str, str]]) -> list[dict[str, Any]]:
    rows = []
    for scheme in ("pair", "template"):
        for metric, _ in METRICS:
            family = [r for r in pairwise if r["cluster_scheme"] == scheme and r["metric"] == metric]
            n_clusters = int(family[0]["n_clusters"])
            method = family[0]["cluster_sign_flip_method"]
            draws = int(family[0]["cluster_sign_flip_draws"])
            floor = 2.0 / (2 ** n_clusters) if method == "exact" else 1.0 / (draws + 1)
            rows.append({
                "cluster_scheme": scheme,
                "metric": metric,
                "n_clusters": n_clusters,
                "comparisons": len(family),
                "holm_significant_0_05": sum(r["significant_holm_0_05"] == "True" for r in family),
                "unadjusted_p_below_0_05": sum(float(r["cluster_sign_flip_p"]) < 0.05 for r in family),
                "bootstrap_ci95_excludes_zero": sum(
                    float(r["cluster_bootstrap_ci95_low_pp"]) > 0 or float(r["cluster_bootstrap_ci95_high_pp"]) < 0
                    for r in family
                ),
                "sign_flip_method": method,
                "smallest_attainable_p": floor,
                "smallest_attainable_holm_p": min(1.0, floor * len(family)),
            })
    return rows


def sign_patterns(
    predictions: list[dict[str, Any]], membership: list[dict[str, str]], pairwise: list[dict[str, str]]
) -> list[dict[str, Any]]:
    template_of = {row["case_id"]: row["template_id"] for row in membership}
    holm = {
        (r["metric"], r["model_1"], r["model_2"]): float(r["cluster_sign_flip_holm_p"])
        for r in pairwise if r["cluster_scheme"] == "template"
    }
    rows = []
    for metric, field in METRICS:
        values: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        for row in predictions:
            if row.get("status") != "succeeded" or row.get("transform") != "original":
                continue
            evaluation = row["evaluation"]
            if metric == "lh" and not evaluation.get("lh_eligible"):
                continue
            values[str(row["model"])][template_of[row["case_id"]]].append(float(evaluation[field] is True))
        models = sorted(values)
        templates = sorted({template for model in models for template in values[model]})
        for model_1, model_2 in itertools.combinations(models, 2):
            diffs = [
                sum(values[model_1][t]) / len(values[model_1][t]) - sum(values[model_2][t]) / len(values[model_2][t])
                for t in templates
            ]
            observed = abs(sum(diffs) / len(diffs))
            if observed == 0.0:
                pvalue = 1.0
            else:
                extreme = sum(
                    abs(sum(s * d for s, d in zip(signs, diffs)) / len(diffs)) >= observed - 1e-12
                    for signs in itertools.product((-1.0, 1.0), repeat=len(diffs))
                )
                pvalue = extreme / (2 ** len(diffs))
            positive = sum(d > 1e-12 for d in diffs)
            negative = sum(d < -1e-12 for d in diffs)
            rows.append({
                "metric": metric,
                "model_1": model_1,
                "model_2": model_2,
                "mean_template_difference_pp_model1_minus_model2": round(100.0 * sum(diffs) / len(diffs), 2),
                "templates_model1_higher": positive,
                "templates_model2_higher": negative,
                "templates_tied": len(diffs) - positive - negative,
                "all_templates_same_sign": int(positive == len(diffs) or negative == len(diffs)),
                "exact_sign_flip_p": pvalue,
                "holm_p_from_clustered_analysis": holm[(metric, model_1, model_2)],
            })
    return rows


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--input", required=True, nargs="+", type=Path, help="External-study JSONL outputs")
    parser.add_argument("--clustered", required=True, type=Path, help="Folder with the existing clustered analysis")
    parser.add_argument("--out", required=True, type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cases = load_jsonl(args.dataset)
    predictions: list[dict[str, Any]] = []
    for path in sorted(args.input):
        predictions.extend(load_jsonl(path))
    membership_path = args.clustered / "external_cluster_membership.csv"
    pairwise_path = args.clustered / "external_clustered_pairwise_comparisons.csv"
    membership = read_csv(membership_path)
    pairwise = read_csv(pairwise_path)

    case_rows, summary = structure(cases)
    outputs = {
        "external_binding_structure_by_case.csv": case_rows,
        "external_binding_structure_summary.csv": summary,
        "external_pairwise_test_summary.csv": test_summary(pairwise),
        "external_template_sign_patterns.csv": sign_patterns(predictions, membership, pairwise),
    }
    for name, rows in outputs.items():
        write_csv(args.out / name, rows)
    manifest = {
        "analysis": "External-study supplement: constraint structure and resolution of the clustered tests (post hoc, exploratory)",
        "status": "Added after the Alpha 8 study freeze; not part of the frozen confirmatory protocol.",
        "dataset": {"path": args.dataset.as_posix(), "sha256": sha256(args.dataset), "cases": len(cases)},
        "inputs": [{"path": p.as_posix(), "sha256": sha256(p)} for p in sorted(args.input)]
        + [{"path": p.as_posix(), "sha256": sha256(p)} for p in (membership_path, pairwise_path)],
        "holm_family_size": FAMILY_SIZE,
        "files": sorted(outputs),
    }
    (args.out / "external_supplement_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"wrote {len(outputs) + 1} files to {args.out}")


if __name__ == "__main__":
    main()
