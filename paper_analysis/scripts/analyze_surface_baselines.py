#!/usr/bin/env python3
"""Cross-validated shallow baselines for Alpha 8 construction leakage.

This analysis uses only prompt-visible scalar features.  It reports both the
binary SAT/UNSAT diagnostic already present in the frozen dataset audit and a
stronger five-way decision baseline (A/B/C/D/NONE).  It never invokes the exact
constraint verifier when constructing features or predictions.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
from sklearn.base import clone
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, confusion_matrix
from sklearn.model_selection import RepeatedStratifiedKFold, StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


CHOICES = ("A", "B", "C", "D", "NONE")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    for row in rows:
        for field in row:
            if field not in fields:
                fields.append(field)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def stats(values: Sequence[float]) -> tuple[float, float, float, float, float]:
    array = np.asarray(values, dtype=float)
    if not len(array):
        return 0.0, 0.0, 0.0, 0.0, 0.0
    return float(array.mean()), float(array.std()), float(array.min()), float(array.max()), float(np.ptp(array))


CONSTRAINT_TYPES = (
    "BUDGET_LEQ",
    "MUST_INCLUDE",
    "MUST_EXCLUDE",
    "EXACT_COUNT",
    "IF_CHOOSE_THEN_CHOOSE",
    "ORDER_BEFORE",
)


def has_explicit_global_contradiction(constraints: Sequence[dict[str, Any]]) -> bool:
    """Mirror the frozen generator's prompt-visible contradiction diagnostic."""
    includes = {str(c["item"]) for c in constraints if c.get("type") == "MUST_INCLUDE"}
    excludes = {str(c["item"]) for c in constraints if c.get("type") == "MUST_EXCLUDE"}
    if includes & excludes:
        return True
    exact_counts = {int(c["count"]) for c in constraints if c.get("type") == "EXACT_COUNT"}
    if len(exact_counts) > 1 or (exact_counts and len(includes) > next(iter(exact_counts))):
        return True
    implications = {
        (str(c["if_item"]), str(c["then_item"]))
        for c in constraints
        if c.get("type") == "IF_CHOOSE_THEN_CHOOSE"
    }
    if any(first in includes and second in excludes for first, second in implications):
        return True
    orders = {
        (str(c["before_item"]), str(c["after_item"]))
        for c in constraints
        if c.get("type") == "ORDER_BEFORE"
    }
    return any((second, first) in orders and first in includes and second in includes for first, second in orders)


def global_surface_features(case: dict[str, Any]) -> tuple[list[float], list[str]]:
    """The same 37 prompt-visible global features used by the frozen audit."""
    constraints = list(case.get("constraints") or [])
    options = list((case.get("options") or {}).values())
    counts = Counter(str(item.get("type")) for item in constraints)
    costs = [float(option.get("cost", 0.0)) for option in options]
    utilities = [float(option.get("utility", 0.0)) for option in options]
    sizes = [float(len(option.get("items") or [])) for option in options]
    budgets = [float(item["budget"]) for item in constraints if item.get("type") == "BUDGET_LEQ"]
    exact_counts = [float(item["count"]) for item in constraints if item.get("type") == "EXACT_COUNT"]
    mentioned: list[str] = []
    for constraint in constraints:
        for key in ("item", "if_item", "then_item", "before_item", "after_item"):
            if key in constraint:
                mentioned.append(str(constraint[key]))
    explicit_contradiction = float(has_explicit_global_contradiction(constraints))
    values = [
        float(len(constraints)),
        *[float(counts.get(kind, 0)) for kind in CONSTRAINT_TYPES],
        explicit_contradiction,
        float(len(set(mentioned))),
        float(len(mentioned)),
        *stats(costs),
        *stats(utilities),
        *stats(sizes),
        float(len(budgets)),
        *stats(budgets),
        float(len(exact_counts)),
        *stats(exact_counts),
    ]
    stat_names = ("mean", "std", "min", "max", "range")
    names = [
        "constraint_count",
        *[f"constraint_type_count__{kind}" for kind in CONSTRAINT_TYPES],
        "explicit_include_exclude_contradiction",
        "unique_mentioned_item_count",
        "mentioned_item_occurrence_count",
        *[f"option_cost__{name}" for name in stat_names],
        *[f"option_utility__{name}" for name in stat_names],
        *[f"option_size__{name}" for name in stat_names],
        "budget_constraint_count",
        *[f"budget__{name}" for name in stat_names],
        "exact_count_constraint_count",
        *[f"exact_count__{name}" for name in stat_names],
    ]
    if len(values) != 37 or len(names) != 37:
        raise AssertionError((len(values), len(names)))
    return values, names


def decision_surface_features(case: dict[str, Any]) -> tuple[list[float], list[str]]:
    """Global features plus label-specific shallow option summaries.

    The additions preserve visible A/B/C/D positions but do not check whether a
    choice satisfies MUST/IF/ORDER constraints.
    """
    values, names = global_surface_features(case)
    constraints = list(case.get("constraints") or [])
    mentioned = {
        str(c[key])
        for c in constraints
        for key in ("item", "if_item", "then_item", "before_item", "after_item")
        if key in c
    }
    budgets = [float(c["budget"]) for c in constraints if c.get("type") == "BUDGET_LEQ"]
    exact_counts = [float(c["count"]) for c in constraints if c.get("type") == "EXACT_COUNT"]
    for label in CHOICES[:-1]:
        option = case["options"][label]
        items = set(str(item) for item in option.get("items") or [])
        item_count = len(option.get("items") or [])
        features = [
            float(option.get("cost", 0.0)),
            float(option.get("utility", 0.0)),
            float(item_count),
            float(len(items & mentioned)),
            float((min(budgets) - float(option.get("cost", 0.0))) if budgets else 0.0),
            float(min((abs(item_count - count) for count in exact_counts), default=0.0)),
        ]
        suffixes = ("cost", "utility", "item_count", "mentioned_overlap", "budget_margin", "exact_count_distance")
        values.extend(features)
        names.extend([f"option_{label}__{suffix}" for suffix in suffixes])
    return values, names


def expected_choice(case: dict[str, Any]) -> str:
    return str((case.get("oracle") or {}).get("expected_choice"))


def is_logical_hallucination(case: dict[str, Any], choice: str) -> bool:
    valid = set((case.get("oracle") or {}).get("valid_choices") or [])
    if choice == "NONE":
        return expected_choice(case) != "NONE"
    return choice not in valid


def model_factories(seed: int) -> dict[str, Callable[[], Any]]:
    return {
        "logistic_l2": lambda: make_pipeline(
            StandardScaler(),
            LogisticRegression(C=1.0, max_iter=5000, class_weight="balanced", random_state=seed),
        ),
        "random_forest_shallow": lambda: RandomForestClassifier(
            n_estimators=100,
            max_depth=5,
            min_samples_leaf=4,
            max_features="sqrt",
            class_weight="balanced",
            random_state=seed,
            n_jobs=1,
        ),
    }


def prediction_metrics(cases: list[dict[str, Any]], y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    lh = [is_logical_hallucination(case, str(choice)) for case, choice in zip(cases, y_pred)]
    matrix = confusion_matrix(y_true, y_pred, labels=list(CHOICES))
    return {
        "n": len(cases),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, y_pred)),
        "logical_hallucination_rate": float(np.mean(lh)),
        "confusion_matrix_json": json.dumps(matrix.tolist(), separators=(",", ":")),
    }


def binary_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    matrix = confusion_matrix(y_true, y_pred, labels=[0, 1])
    return {
        "n": len(y_true),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, y_pred)),
        "confusion_matrix_json": json.dumps(matrix.tolist(), separators=(",", ":")),
    }


def repeated_oof(
    cases: list[dict[str, Any]],
    feature_fn: Callable[[dict[str, Any]], tuple[list[float], list[str]]],
    label_fn: Callable[[dict[str, Any]], Any],
    binary: bool,
    repeats: int,
    seed: int,
) -> tuple[list[dict[str, Any]], list[str]]:
    vectors = [feature_fn(case) for case in cases]
    names = vectors[0][1]
    if any(item[1] != names for item in vectors):
        raise ValueError("Feature-name mismatch")
    x = np.asarray([item[0] for item in vectors], dtype=float)
    y = np.asarray([label_fn(case) for case in cases])
    split = RepeatedStratifiedKFold(n_splits=5, n_repeats=repeats, random_state=seed)
    factories = model_factories(seed)
    rows: list[dict[str, Any]] = []
    predictions: dict[tuple[str, int], np.ndarray] = {}
    for repeat in range(repeats):
        for name in factories:
            predictions[(name, repeat)] = np.empty(len(cases), dtype=int if binary else object)
    for split_index, (train, test) in enumerate(split.split(x, y)):
        repeat = split_index // 5
        for name, factory in factories.items():
            model = factory()
            model.fit(x[train], y[train])
            predictions[(name, repeat)][test] = model.predict(x[test])
    for (name, repeat), pred in sorted(predictions.items()):
        metrics = binary_metrics(y, pred.astype(int)) if binary else prediction_metrics(cases, y, pred)
        rows.append({"model": name, "repeat": repeat + 1, **metrics})
    return rows, names


def summarize_repeats(rows: list[dict[str, Any]], scope: str, task: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["model"]].append(row)
    metric_names = ["accuracy", "balanced_accuracy"]
    if task == "five_way_decision":
        metric_names.append("logical_hallucination_rate")
    for model, group in sorted(grouped.items()):
        output: dict[str, Any] = {
            "scope": scope,
            "task": task,
            "model": model,
            "n": group[0]["n"],
            "repeats": len(group),
            "folds_per_repeat": 5,
        }
        for metric in metric_names:
            values = np.asarray([row[metric] for row in group], dtype=float)
            output[f"{metric}_mean_pct"] = round(100 * float(values.mean()), 3)
            output[f"{metric}_min_pct"] = round(100 * float(values.min()), 3)
            output[f"{metric}_max_pct"] = round(100 * float(values.max()), 3)
            output[f"{metric}_sd_pp"] = round(100 * float(values.std(ddof=1)), 3)
        result.append(output)
    return result


def domain_holdout(cases: list[dict[str, Any]], seed: int) -> list[dict[str, Any]]:
    vectors = [decision_surface_features(case) for case in cases]
    x = np.asarray([item[0] for item in vectors], dtype=float)
    y = np.asarray([expected_choice(case) for case in cases])
    domains = np.asarray([case["domain"] for case in cases])
    rows: list[dict[str, Any]] = []
    for held_out in sorted(set(domains)):
        train = np.flatnonzero(domains != held_out)
        test = np.flatnonzero(domains == held_out)
        for name, factory in model_factories(seed).items():
            model = factory()
            model.fit(x[train], y[train])
            pred = model.predict(x[test])
            subset = [cases[index] for index in test]
            metrics = prediction_metrics(subset, y[test], pred)
            rows.append({"held_out_domain": held_out, "model": name, **metrics})
    for name in model_factories(seed):
        group = [row for row in rows if row["model"] == name]
        total = sum(row["n"] for row in group)
        rows.append(
            {
                "held_out_domain": "MACRO_AVERAGE",
                "model": name,
                "n": total,
                "accuracy": sum(row["accuracy"] * row["n"] for row in group) / total,
                "balanced_accuracy": sum(row["balanced_accuracy"] * row["n"] for row in group) / total,
                "logical_hallucination_rate": sum(row["logical_hallucination_rate"] * row["n"] for row in group) / total,
                "confusion_matrix_json": "NA",
            }
        )
    return rows


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--seed", type=int, default=20260813)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    cases = load_jsonl(args.dataset)
    if len(cases) != 240:
        raise ValueError(f"Expected 240 main cases, found {len(cases)}")
    scopes = {
        "all_sat_vs_unsat": cases,
        "sat_vs_candidate_set_unsat": [
            case
            for case in cases
            if not case["is_intended_unsat"]
            or case.get("generation", {}).get("satisfiability_subtype") == "candidate_set_unsat"
        ],
    }
    binary_raw: list[dict[str, Any]] = []
    binary_summary: list[dict[str, Any]] = []
    feature_rows: list[dict[str, Any]] = []
    for scope, subset in scopes.items():
        rows, names = repeated_oof(
            subset,
            global_surface_features,
            lambda case: int(bool(case["is_intended_unsat"])),
            True,
            args.repeats,
            args.seed,
        )
        for row in rows:
            row["scope"] = scope
        binary_raw.extend(rows)
        binary_summary.extend(summarize_repeats(rows, scope, "binary_sat_unsat"))
        if not feature_rows:
            feature_rows.extend({"feature_set": "global_37", "feature_index": i, "feature_name": name} for i, name in enumerate(names))

    decision_raw, decision_names = repeated_oof(
        cases,
        decision_surface_features,
        expected_choice,
        False,
        args.repeats,
        args.seed,
    )
    decision_summary = summarize_repeats(decision_raw, "all_main_cases", "five_way_decision")
    feature_rows.extend(
        {"feature_set": "decision_61", "feature_index": i, "feature_name": name}
        for i, name in enumerate(decision_names)
    )
    holdout = domain_holdout(cases, args.seed)

    write_csv(args.out / "surface_binary_repeated_cv_raw.csv", binary_raw)
    write_csv(args.out / "surface_binary_repeated_cv_summary.csv", binary_summary)
    write_csv(args.out / "surface_decision_repeated_cv_raw.csv", decision_raw)
    write_csv(args.out / "surface_decision_repeated_cv_summary.csv", decision_summary)
    write_csv(args.out / "surface_decision_domain_holdout.csv", holdout)
    write_csv(args.out / "surface_feature_dictionary.csv", feature_rows)
    manifest = {
        "analysis": "Prompt-visible shallow leakage and decision baselines",
        "dataset": {"file": args.dataset.name, "sha256": sha256(args.dataset), "n": len(cases)},
        "repeated_cv": {"folds": 5, "repeats": args.repeats, "seed": args.seed},
        "models": list(model_factories(args.seed)),
        "feature_sets": {
            "global_37": "Exact global scalar design of the frozen leakage audit",
            "decision_61": "Global 37 plus six label-specific option summaries for each of A/B/C/D",
        },
        "prohibited_features": [
            "oracle fields",
            "generation metadata",
            "case identifiers",
            "candidate validity",
            "verifier outputs",
        ],
        "interpretation": (
            "These are diagnostic baselines, not exact constraint solvers. Repeated-CV ranges describe "
            "fold-assignment sensitivity and are not confidence intervals over newly sampled cases."
        ),
        "files": [
            "surface_binary_repeated_cv_raw.csv",
            "surface_binary_repeated_cv_summary.csv",
            "surface_decision_repeated_cv_raw.csv",
            "surface_decision_repeated_cv_summary.csv",
            "surface_decision_domain_holdout.csv",
            "surface_feature_dictionary.csv",
        ],
    }
    (args.out / "surface_baseline_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote shallow baselines to {args.out}")


if __name__ == "__main__":
    main()
