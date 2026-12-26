#!/usr/bin/env python3
"""Post hoc structural analysis of binding versus non-binding constraints.

A stated hard constraint is called *binding* in a case when at least one of the
four displayed options violates it; otherwise it is *non-binding* (no displayed
option violates it, so it cannot change which options are valid).

This script was added after the Alpha 8 study freeze. It is exploratory and is
not part of the frozen confirmatory protocol. It reads the frozen controlled
benchmark and the archived Main outputs and reports:

* the binding/non-binding structure of every case and constraint type;
* original-case Decision Accuracy and Logical Hallucination by the number of
  binding constraints (satisfiable and candidate-set UNSAT cases);
* the same outcomes by nominal complexity level among cases with exactly one
  binding constraint (distractor-constraint load);
* constraint-type violation rates restricted to binding constraints, with the
  rate expected if a candidate were chosen uniformly at random.

No model is called and no prediction is changed. Constraint violations are
taken from the frozen verifier.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval.statistics import holm_adjust, wilson_interval  # noqa: E402
from constraint_eval.verifier import CANDIDATE_LABELS, verify_candidate  # noqa: E402

LEVELS = ("low", "medium", "high")
CONTROL_SUBTYPE = "global_contradiction_unsat"
OUTCOMES = (("accuracy", "decision_accuracy"), ("logical_hallucination", "logical_hallucination"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
    """Write UTF-8 CSV with LF line endings (matches the repository's .gitattributes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        if not rows:
            return
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def pct(value: float) -> float:
    return round(100.0 * value, 2)


def fisher_exact_two_sided(a: int, b: int, c: int, d: int) -> float:
    """Two-sided Fisher exact p-value for the table [[a, b], [c, d]]."""
    row1, row2, col1, n = a + b, c + d, a + c, a + b + c + d
    denominator = math.comb(n, col1)

    def prob(x: int) -> float:
        return math.comb(row1, x) * math.comb(row2, col1 - x) / denominator

    observed = prob(a)
    low, high = max(0, col1 - row2), min(row1, col1)
    total = sum(p for p in (prob(x) for x in range(low, high + 1)) if p <= observed * (1 + 1e-9))
    return min(1.0, total)


def newcombe_difference(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float]:
    """Newcombe (Wilson-score) 95% interval for p1 - p2 with independent groups."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson_interval(k1, n1)
    l2, u2 = wilson_interval(k2, n2)
    diff = p1 - p2
    return (
        diff - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2),
        diff + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2),
    )


def case_structure(cases: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    case_rows: list[dict[str, Any]] = []
    constraint_rows: list[dict[str, Any]] = []
    for case in cases:
        violated_by_label = {
            label: set(verify_candidate(case, label).violated_constraint_ids) for label in CANDIDATE_LABELS
        }
        binding = 0
        eliminates_all = False
        for constraint in case["constraints"]:
            cid = str(constraint["id"])
            count = sum(cid in violated_by_label[label] for label in CANDIDATE_LABELS)
            binding += count > 0
            eliminates_all = eliminates_all or count == len(CANDIDATE_LABELS)
            constraint_rows.append({
                "case_id": case["case_id"],
                "constraint_id": cid,
                "constraint_type": constraint["type"],
                "options_violating": count,
                "binding": int(count > 0),
            })
        total = len(case["constraints"])
        case_rows.append({
            "case_id": case["case_id"],
            "domain": case["domain"],
            "complexity_level": case["complexity_level"],
            "satisfiability_subtype": case["generation"]["satisfiability_subtype"],
            "stated_constraints": total,
            "binding_constraints": binding,
            "nonbinding_constraints": total - binding,
            "max_violations_by_one_option": max(len(ids) for ids in violated_by_label.values()),
            "one_constraint_violated_by_all_options": int(eliminates_all),
        })
    return case_rows, constraint_rows


def structure_summary(case_rows: list[dict[str, Any]], constraint_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    total = len(constraint_rows)
    nonbinding = sum(1 for row in constraint_rows if not row["binding"])
    rows.append({"scope": "all_cases", "level": "all", "quantity": "stated_constraints", "value": total})
    rows.append({"scope": "all_cases", "level": "all", "quantity": "nonbinding_constraints", "value": nonbinding})
    rows.append({"scope": "all_cases", "level": "all", "quantity": "nonbinding_pct", "value": pct(nonbinding / total)})
    rows.append({
        "scope": "all_cases", "level": "all", "quantity": "cases_with_exactly_one_binding_constraint",
        "value": sum(1 for row in case_rows if row["binding_constraints"] == 1),
    })
    for level in LEVELS:
        group = [row for row in case_rows if row["complexity_level"] == level]
        rows.append({
            "scope": "complexity_level", "level": level, "quantity": "mean_binding_constraints",
            "value": round(sum(row["binding_constraints"] for row in group) / len(group), 2),
        })
        for count in sorted({row["binding_constraints"] for row in case_rows}):
            rows.append({
                "scope": "complexity_level", "level": level, "quantity": f"cases_with_{count}_binding",
                "value": sum(1 for row in group if row["binding_constraints"] == count),
            })
    for subtype in sorted({row["satisfiability_subtype"] for row in case_rows}):
        group = [row for row in case_rows if row["satisfiability_subtype"] == subtype]
        for count in sorted({row["binding_constraints"] for row in case_rows}):
            rows.append({
                "scope": "satisfiability_subtype", "level": subtype, "quantity": f"cases_with_{count}_binding",
                "value": sum(1 for row in group if row["binding_constraints"] == count),
            })
        rows.append({
            "scope": "satisfiability_subtype", "level": subtype, "quantity": "max_violations_by_one_option",
            "value": max(row["max_violations_by_one_option"] for row in group),
        })
        rows.append({
            "scope": "satisfiability_subtype", "level": subtype,
            "quantity": "cases_where_one_constraint_is_violated_by_all_options",
            "value": sum(row["one_constraint_violated_by_all_options"] for row in group),
        })
    return rows


def type_summary(constraint_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for kind in sorted({row["constraint_type"] for row in constraint_rows}):
        group = [row for row in constraint_rows if row["constraint_type"] == kind]
        binding = [row for row in group if row["binding"]]
        rows.append({
            "constraint_type": kind,
            "stated": len(group),
            "binding": len(binding),
            "binding_pct": pct(len(binding) / len(group)),
            "mean_options_violating_when_binding": round(
                sum(row["options_violating"] for row in binding) / len(binding), 2
            ) if binding else "NA",
        })
    return rows


def rate_rows(model: str, records: Sequence[dict[str, Any]], level_name: str, level: Any) -> list[dict[str, Any]]:
    rows = []
    for outcome, field in OUTCOMES:
        eligible = [r for r in records if r["evaluation"][field] is not None]
        k = sum(bool(r["evaluation"][field]) for r in eligible)
        n = len(eligible)
        low, high = wilson_interval(k, n)
        rows.append({
            "model": model, "outcome": outcome, level_name: level, "events": k, "n": n,
            "rate_pct": pct(k / n), "ci95_low_pct": pct(low), "ci95_high_pct": pct(high),
        })
    return rows


def analyze(cases: list[dict[str, Any]], predictions: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    case_rows, constraint_rows = case_structure(cases)
    by_case = {row["case_id"]: row for row in case_rows}
    options_violating = {(row["case_id"], row["constraint_id"]): row["options_violating"] for row in constraint_rows}

    succeeded = [row for row in predictions if row.get("status") == "succeeded"]
    models = sorted({str(row["model"]) for row in succeeded})
    originals: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in succeeded:
        if row["transform"] == "original":
            originals[str(row["model"])].append(row)

    by_binding: list[dict[str, Any]] = []
    contrast: list[dict[str, Any]] = []
    by_distractor: list[dict[str, Any]] = []
    for model in models:
        noncontrol = [
            r for r in originals[model]
            if by_case[r["case_id"]]["satisfiability_subtype"] != CONTROL_SUBTYPE
        ]
        groups: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for record in noncontrol:
            groups[by_case[record["case_id"]]["binding_constraints"]].append(record)
        for count in sorted(groups):
            by_binding.extend(rate_rows(model, groups[count], "binding_constraints", count))
        for outcome, field in OUTCOMES:
            k1 = sum(bool(r["evaluation"][field]) for r in groups[1])
            k2 = sum(bool(r["evaluation"][field]) for r in groups[2])
            n1, n2 = len(groups[1]), len(groups[2])
            low, high = newcombe_difference(k2, n2, k1, n1)
            contrast.append({
                "model": model, "outcome": outcome,
                "one_binding_rate_pct": pct(k1 / n1), "one_binding_n": n1,
                "two_binding_rate_pct": pct(k2 / n2), "two_binding_n": n2,
                "difference_pp_two_minus_one": round(100.0 * (k2 / n2 - k1 / n1), 2),
                "newcombe_ci95_low_pp": round(100.0 * low, 2),
                "newcombe_ci95_high_pp": round(100.0 * high, 2),
                "fisher_exact_p": fisher_exact_two_sided(k1, n1 - k1, k2, n2 - k2),
            })
        for level in LEVELS:
            group = [r for r in groups[1] if by_case[r["case_id"]]["complexity_level"] == level]
            for row in rate_rows(model, group, "complexity_level", level):
                row["nonbinding_constraints"] = by_case[group[0]["case_id"]]["nonbinding_constraints"]
                by_distractor.append(row)

    for outcome, _ in OUTCOMES:
        rows = [row for row in contrast if row["outcome"] == outcome]
        for row, adjusted in zip(rows, holm_adjust([row["fisher_exact_p"] for row in rows])):
            row["fisher_exact_holm_p"] = adjusted

    buckets: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: {"all_n": 0, "all_v": 0, "bind_n": 0, "bind_v": 0, "expected": 0.0}
    )
    for row in succeeded:
        evaluation = row["evaluation"]
        if evaluation["choice"] not in CANDIDATE_LABELS or not evaluation.get("lh_eligible"):
            continue
        violated = set(evaluation["verifier_violated_constraints"])
        for constraint in row["payload"]["transformed_case"]["constraints"]:
            cid = str(constraint["id"])
            bucket = buckets[(str(row["model"]), str(constraint["type"]))]
            hit = int(cid in violated)
            bucket["all_n"] += 1
            bucket["all_v"] += hit
            count = options_violating[(row["case_id"], cid)]
            if count > 0:
                bucket["bind_n"] += 1
                bucket["bind_v"] += hit
                bucket["expected"] += count / len(CANDIDATE_LABELS)
    violation_rows = []
    for (model, kind), b in sorted(buckets.items()):
        low, high = wilson_interval(int(b["bind_v"]), int(b["bind_n"]))
        observed = b["bind_v"] / b["bind_n"]
        reference = b["expected"] / b["bind_n"]
        violation_rows.append({
            "model": model, "constraint_type": kind,
            "all_stated_violations": int(b["all_v"]), "all_stated_exposures": int(b["all_n"]),
            "all_stated_rate_pct": pct(b["all_v"] / b["all_n"]),
            "binding_violations": int(b["bind_v"]), "binding_exposures": int(b["bind_n"]),
            "binding_rate_pct": pct(observed), "binding_ci95_low_pct": pct(low), "binding_ci95_high_pct": pct(high),
            "random_candidate_reference_pct": pct(reference),
            "observed_to_reference_ratio": round(observed / reference, 2),
        })

    return {
        "binding_structure_by_case.csv": case_rows,
        "binding_structure_summary.csv": structure_summary(case_rows, constraint_rows),
        "binding_by_constraint_type.csv": type_summary(constraint_rows),
        "outcomes_by_binding_count.csv": by_binding,
        "binding_count_contrast.csv": contrast,
        "outcomes_by_distractor_load.csv": by_distractor,
        "constraint_violation_binding_only.csv": violation_rows,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--input", required=True, nargs="+", type=Path, help="Main-study JSONL outputs")
    parser.add_argument("--out", required=True, type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cases = load_jsonl(args.dataset)
    predictions: list[dict[str, Any]] = []
    for path in sorted(args.input):
        predictions.extend(load_jsonl(path))
    outputs = analyze(cases, predictions)
    for name, rows in outputs.items():
        write_csv(args.out / name, rows)
    manifest = {
        "analysis": "Binding versus non-binding constraint structure (post hoc, exploratory)",
        "status": "Added after the Alpha 8 study freeze; not part of the frozen confirmatory protocol.",
        "definition": "A stated constraint is binding in a case when at least one of the four displayed options violates it.",
        "dataset": {"path": args.dataset.as_posix(), "sha256": sha256(args.dataset), "cases": len(cases)},
        "inputs": [{"path": path.as_posix(), "sha256": sha256(path)} for path in sorted(args.input)],
        "records": len(predictions),
        "files": sorted(outputs),
    }
    (args.out / "binding_constraints_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"wrote {len(outputs) + 1} files to {args.out}")


if __name__ == "__main__":
    main()
