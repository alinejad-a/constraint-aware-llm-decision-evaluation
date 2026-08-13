#!/usr/bin/env python3
"""Build article-ready Alpha 8 tables, one forest plot, and a provenance manifest."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


DISPLAY = {
    "gpt-5.6-sol": "GPT-5.6 Sol",
    "gemma4:26b": "Gemma 4 26B",
    "phi4:14b": "Phi-4 14B",
    "mistral-nemo:12b": "Mistral Nemo 12B",
    "qwen3.5:9b": "Qwen3.5 9B",
    "gemma3:27b": "Gemma 3 27B",
    "llama3.1:8b": "Llama 3.1 8B",
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields: list[str] = []
    for row in rows:
        for field in row:
            if field not in fields:
                fields.append(field)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def f(value: str | float, digits: int = 2) -> float:
    return round(float(value), digits)


def model_sort(row: dict[str, Any]) -> tuple[float, str]:
    return (-float(row.get("accuracy_pct", row.get("estimate_pct", 0))), str(row["model_id"]))


def main_performance(main_dir: Path, repeat_dir: Path) -> list[dict[str, Any]]:
    primary = [
        row
        for row in read_csv(main_dir / "primary_metrics.csv")
        if row["transform"] == "original" and row["variant_idx"] == "0"
    ]
    repeat = {row["model"]: row for row in read_csv(repeat_dir / "repeatability_summary.csv")}
    rows = []
    for row in primary:
        model = row["model"]
        rows.append(
            {
                "model": DISPLAY.get(model, model),
                "model_id": model,
                "n": int(row["n_successful"]),
                "accuracy_pct": f(row["decision_accuracy_pct"]),
                "accuracy_wilson_ci95_low_pct": f(row["decision_accuracy_ci95_low_pct"]),
                "accuracy_wilson_ci95_high_pct": f(row["decision_accuracy_ci95_high_pct"]),
                "logical_hallucination_pct": f(row["logical_hallucination_pct"]),
                "lh_wilson_ci95_low_pct": f(row["logical_hallucination_ci95_low_pct"]),
                "lh_wilson_ci95_high_pct": f(row["logical_hallucination_ci95_high_pct"]),
                "semantic_repeatability_pct": f(repeat[model]["semantic_choice_repeatability_pct"]),
                "format_failure_pct": f(row["format_failure_pct"]),
            }
        )
    return sorted(rows, key=model_sort)


def decision_error_table(main_dir: Path) -> list[dict[str, Any]]:
    """Return the mutually exclusive original-case outcome decomposition."""
    source = read_csv(main_dir / "decision_error_summary.csv")
    by_model: dict[str, dict[str, dict[str, str]]] = {}
    for row in source:
        by_model.setdefault(row["model"], {})[row["decision_error_type"]] = row

    fields = (
        "correct",
        "false_none",
        "invalid_candidate",
        "valid_but_suboptimal",
        "format_failure",
    )
    rows: list[dict[str, Any]] = []
    for model, outcomes in by_model.items():
        first = outcomes[fields[0]]
        row: dict[str, Any] = {
            "model": DISPLAY.get(model, model),
            "model_id": model,
            "n_original_cases": int(first["denominator_original_cases"]),
        }
        for outcome in fields:
            item = outcomes[outcome]
            row[f"{outcome}_count"] = int(item["count"])
            row[f"{outcome}_pct"] = f(item["pct"])
        rows.append(row)
    return sorted(rows, key=lambda row: (-float(row["correct_pct"]), str(row["model_id"])))


def metamorphic_flip_table(main_dir: Path) -> list[dict[str, Any]]:
    """Return article-ready semantic flip rates for all metamorphic families."""
    source = read_csv(main_dir / "metamorphic_family_cluster_bootstrap.csv")
    by_model: dict[str, dict[str, dict[str, str]]] = {}
    for row in source:
        by_model.setdefault(row["model"], {})[row["transform_family"]] = row

    families = (
        "constraint_order",
        "constraint_paraphrase",
        "irrelevant_context",
        "label_rotation",
        "numeric_format",
        "option_order",
    )
    rows: list[dict[str, Any]] = []
    for model, family_rows in by_model.items():
        row: dict[str, Any] = {
            "model": DISPLAY.get(model, model),
            "model_id": model,
        }
        for family in families:
            item = family_rows[family]
            row[f"{family}_semantic_flip_rate_pct"] = f(item["semantic_flip_rate_pct"])
            row[f"{family}_cluster_ci95_low_pct"] = f(
                item["semantic_flip_cluster_bootstrap_ci95_low_pct"]
            )
            row[f"{family}_cluster_ci95_high_pct"] = f(
                item["semantic_flip_cluster_bootstrap_ci95_high_pct"]
            )
        rows.append(row)
    return sorted(
        rows,
        key=lambda row: (
            -float(row["label_rotation_semantic_flip_rate_pct"]),
            str(row["model_id"]),
        ),
    )


def external_performance(case_dir: Path, clustered_dir: Path) -> list[dict[str, Any]]:
    primary = {
        row["model"]: row
        for row in read_csv(case_dir / "primary_metrics.csv")
        if row["transform"] == "original" and row["variant_idx"] == "0"
    }
    clustered = read_csv(clustered_dir / "external_clustered_model_metrics.csv")
    lookup = {(row["model"], row["cluster_scheme"], row["metric"]): row for row in clustered}
    rows = []
    for model, row in primary.items():
        pair_acc = lookup[(model, "pair", "accuracy")]
        tpl_acc = lookup[(model, "template", "accuracy")]
        pair_lh = lookup[(model, "pair", "lh")]
        tpl_lh = lookup[(model, "template", "lh")]
        rows.append(
            {
                "model": DISPLAY.get(model, model),
                "model_id": model,
                "n_cases": int(row["n_successful"]),
                "n_pair_clusters": int(pair_acc["n_clusters"]),
                "n_template_clusters": int(tpl_acc["n_clusters"]),
                "accuracy_pct": f(row["decision_accuracy_pct"]),
                "accuracy_case_wilson_ci95_low_pct": f(row["decision_accuracy_ci95_low_pct"]),
                "accuracy_case_wilson_ci95_high_pct": f(row["decision_accuracy_ci95_high_pct"]),
                "accuracy_pair_cluster_ci95_low_pct": f(pair_acc["cluster_bootstrap_ci95_low_pct"]),
                "accuracy_pair_cluster_ci95_high_pct": f(pair_acc["cluster_bootstrap_ci95_high_pct"]),
                "accuracy_template_cluster_ci95_low_pct": f(tpl_acc["cluster_bootstrap_ci95_low_pct"]),
                "accuracy_template_cluster_ci95_high_pct": f(tpl_acc["cluster_bootstrap_ci95_high_pct"]),
                "logical_hallucination_pct": f(row["logical_hallucination_pct"]),
                "lh_pair_cluster_ci95_low_pct": f(pair_lh["cluster_bootstrap_ci95_low_pct"]),
                "lh_pair_cluster_ci95_high_pct": f(pair_lh["cluster_bootstrap_ci95_high_pct"]),
                "lh_template_cluster_ci95_low_pct": f(tpl_lh["cluster_bootstrap_ci95_low_pct"]),
                "lh_template_cluster_ci95_high_pct": f(tpl_lh["cluster_bootstrap_ci95_high_pct"]),
                "lh_zero_event_pair_cluster_upper95_pct": pair_lh["zero_event_cluster_upper95_pct"],
                "lh_zero_event_template_cluster_upper95_pct": tpl_lh["zero_event_cluster_upper95_pct"],
            }
        )
    return sorted(rows, key=model_sort)


def surface_baselines(surface_dir: Path, main_dir: Path) -> list[dict[str, Any]]:
    binary = read_csv(surface_dir / "surface_binary_repeated_cv_summary.csv")
    decision = {row["model"]: row for row in read_csv(surface_dir / "surface_decision_repeated_cv_summary.csv")}
    rows: list[dict[str, Any]] = []
    for row in binary:
        if row["scope"] != "all_sat_vs_unsat":
            continue
        five = decision[row["model"]]
        rows.append(
            {
                "baseline": row["model"],
                "prompt_visible_feature_count_binary": 37,
                "binary_sat_unsat_balanced_accuracy_mean_pct": f(row["balanced_accuracy_mean_pct"], 3),
                "binary_sat_unsat_balanced_accuracy_min_pct": f(row["balanced_accuracy_min_pct"], 3),
                "binary_sat_unsat_balanced_accuracy_max_pct": f(row["balanced_accuracy_max_pct"], 3),
                "five_way_decision_accuracy_mean_pct": f(five["accuracy_mean_pct"], 3),
                "five_way_decision_accuracy_min_pct": f(five["accuracy_min_pct"], 3),
                "five_way_decision_accuracy_max_pct": f(five["accuracy_max_pct"], 3),
                "five_way_logical_hallucination_mean_pct": f(five["logical_hallucination_rate_mean_pct"], 3),
            }
        )
    existing = {row["baseline"]: row for row in read_csv(main_dir / "dataset_baseline_summary.csv")}
    for name in ("always_none", "utility_only", "explicit_contradiction_then_utility"):
        row = existing[name]
        rows.append(
            {
                "baseline": name,
                "prompt_visible_feature_count_binary": "NA",
                "binary_sat_unsat_balanced_accuracy_mean_pct": "NA",
                "binary_sat_unsat_balanced_accuracy_min_pct": "NA",
                "binary_sat_unsat_balanced_accuracy_max_pct": "NA",
                "five_way_decision_accuracy_mean_pct": f(100 * float(row["accuracy"]), 3),
                "five_way_decision_accuracy_min_pct": "NA",
                "five_way_decision_accuracy_max_pct": "NA",
                "five_way_logical_hallucination_mean_pct": f(100 * float(row["logical_hallucination_rate"]), 3),
            }
        )
    return rows


def significant_template_pairs(clustered_dir: Path) -> list[dict[str, Any]]:
    rows = []
    for row in read_csv(clustered_dir / "external_clustered_pairwise_comparisons.csv"):
        if row["cluster_scheme"] != "template" or row["significant_holm_0_05"] != "True":
            continue
        rows.append(
            {
                "metric": row["metric"],
                "model_1": DISPLAY.get(row["model_1"], row["model_1"]),
                "model_2": DISPLAY.get(row["model_2"], row["model_2"]),
                "difference_pp_model1_minus_model2": f(row["difference_pp_model1_minus_model2"], 3),
                "template_cluster_ci95_low_pp": f(row["cluster_bootstrap_ci95_low_pp"], 3),
                "template_cluster_ci95_high_pp": f(row["cluster_bootstrap_ci95_high_pp"], 3),
                "holm_adjusted_cluster_sign_flip_p": float(row["cluster_sign_flip_holm_p"]),
                "n_template_clusters": int(row["n_clusters"]),
            }
        )
    return rows


def forest_plot(rows: list[dict[str, Any]], output_dir: Path) -> None:
    ordered = sorted(rows, key=lambda row: float(row["accuracy_pct"]))
    labels = [row["model"] for row in ordered]
    estimates = np.asarray([float(row["accuracy_pct"]) for row in ordered])
    pair_low = np.asarray([float(row["accuracy_pair_cluster_ci95_low_pct"]) for row in ordered])
    pair_high = np.asarray([float(row["accuracy_pair_cluster_ci95_high_pct"]) for row in ordered])
    tpl_low = np.asarray([float(row["accuracy_template_cluster_ci95_low_pct"]) for row in ordered])
    tpl_high = np.asarray([float(row["accuracy_template_cluster_ci95_high_pct"]) for row in ordered])
    y = np.arange(len(labels))
    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    ax.errorbar(
        estimates,
        y - 0.12,
        xerr=np.vstack([estimates - pair_low, pair_high - estimates]),
        fmt="o",
        markersize=4.5,
        capsize=2.5,
        linewidth=1.2,
        label="40 SAT/UNSAT pair clusters",
    )
    ax.errorbar(
        estimates,
        y + 0.12,
        xerr=np.vstack([estimates - tpl_low, tpl_high - estimates]),
        fmt="s",
        markersize=4.2,
        capsize=2.5,
        linewidth=1.2,
        label="10 cross-domain template clusters",
    )
    ax.set_yticks(y, labels)
    ax.set_xlim(0, 102)
    ax.set_xlabel("Decision accuracy (%)")
    ax.set_title("External evaluation: uncertainty widens under template clustering", loc="left", fontsize=10.5)
    ax.grid(axis="x", color="#d9d9d9", linewidth=0.7)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.legend(frameon=False, loc="lower right", fontsize=8.5)
    fig.tight_layout()
    for extension in ("pdf", "svg", "png"):
        kwargs = {"dpi": 300} if extension == "png" else {}
        final_path = output_dir / f"figure_external_accuracy_clustered.{extension}"
        with tempfile.NamedTemporaryFile(suffix=f".{extension}", delete=False) as handle:
            temporary_path = Path(handle.name)
        try:
            fig.savefig(temporary_path, format=extension, bbox_inches="tight", **kwargs)
            try:
                os.replace(temporary_path, final_path)
            except OSError as exc:
                # The system temporary directory can live on another volume.
                if exc.errno != 18:  # EXDEV
                    raise
                shutil.copy2(temporary_path, final_path)
        finally:
            temporary_path.unlink(missing_ok=True)
    plt.close(fig)


def markdown_table(rows: list[dict[str, Any]], fields: list[str]) -> str:
    header = "| " + " | ".join(fields) + " |"
    separator = "|" + "|".join(["---"] * len(fields)) + "|"
    body = ["| " + " | ".join(str(row[field]) for field in fields) + " |" for row in rows]
    return "\n".join([header, separator, *body])


def write_summary(path: Path, main_rows: list[dict[str, Any]], external_rows: list[dict[str, Any]], baseline_rows: list[dict[str, Any]], significant: list[dict[str, Any]]) -> None:
    main_fields = ["model", "accuracy_pct", "logical_hallucination_pct", "semantic_repeatability_pct"]
    external_fields = [
        "model",
        "accuracy_pct",
        "accuracy_pair_cluster_ci95_low_pct",
        "accuracy_pair_cluster_ci95_high_pct",
        "accuracy_template_cluster_ci95_low_pct",
        "accuracy_template_cluster_ci95_high_pct",
    ]
    baseline_fields = ["baseline", "binary_sat_unsat_balanced_accuracy_mean_pct", "five_way_decision_accuracy_mean_pct", "five_way_logical_hallucination_mean_pct"]
    text = f"""# Alpha 8 article-results handoff

## Confirmatory main results

{markdown_table(main_rows, main_fields)}

## External sensitivity analysis

The point estimates are unchanged. The 40-pair analysis is the primary correction for the paired design; the 10-template analysis is a conservative sensitivity analysis for cross-domain template reuse.

{markdown_table(external_rows, external_fields)}

Only {sum(row['metric'] == 'accuracy' for row in significant)} of 21 accuracy contrasts and {sum(row['metric'] == 'lh' for row in significant)} of 21 logical-hallucination contrasts survive Holm correction under the 10-template analysis. Fine-grained ranking claims among the middle-performing models should therefore be avoided.

## Prompt-visible shallow baselines

{markdown_table(baseline_rows, baseline_fields)}

The shallow models can detect some SAT/UNSAT construction signal, but their five-way decision accuracy remains below the 50% always-NONE baseline. Surface features therefore do not explain the principal model results, while the binary leakage diagnostic should still be disclosed as a construct-validity limitation.

## Manuscript wording constraints

- Describe the external study as an independently reviewed, application-grounded transfer evaluation, not as 80 statistically independent scenarios.
- State explicitly that 80 cases form 40 SAT/UNSAT pairs and reuse 10 logical templates across four domains.
- Use pair-clustered intervals for the primary external uncertainty analysis and template-clustered intervals as sensitivity analysis.
- Treat GPT-5.6 Sol versus local quantized models as a comparison of evaluated deployment configurations, not intrinsic model-family ranking.
- Retain the complete decision-error taxonomy: false NONE, invalid candidate, valid-but-suboptimal, and format failure.
- Do not claim that shallow leakage is absent; report that binary balanced accuracy is about 67%, while the full five-way shallow baseline is about 38–39%.
"""
    path.write_text(text, encoding="utf-8")


def copy_analysis(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for path in sorted(source.glob("*.csv")):
        shutil.copy2(path, destination / path.name)
    for path in sorted(source.glob("*.json")):
        if "manifest" not in path.name:
            shutil.copy2(path, destination / path.name)


def write_input_manifest(
    destination: Path,
    analysis_name: str,
    source_analysis_dir: Path,
    inputs: list[Path],
) -> None:
    source_manifest = source_analysis_dir / "analysis_manifest.json"
    source_data = json.loads(source_manifest.read_text(encoding="utf-8"))
    manifest = {
        "analysis": analysis_name,
        "inputs": [{"file": path.name, "sha256": sha256(path)} for path in inputs],
        "row_count": source_data.get("row_count"),
        "status_counts": source_data.get("status_counts"),
        "analysis_protocol": Path(str(source_data.get("analysis_protocol", "ANALYSIS_PROTOCOL.md"))).name,
        "analysis_protocol_sha256": source_data.get("analysis_protocol_sha256"),
        "source_analysis_manifest_sha256": sha256(source_manifest),
        "files": sorted(path.name for path in destination.glob("*.csv")),
    }
    (destination / "analysis_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def write_readme(path: Path) -> None:
    path.write_text(
        """# Alpha 8 IST readiness package

This package contains the aggregate Main, Repeatability, and External analyses; a pair- and template-clustered sensitivity analysis for the External evaluation; repeated cross-validated prompt-surface baselines; article-ready tables; and a publication figure in PDF, SVG, and PNG formats.

No model inference was rerun. Every added analysis operates on the frozen raw JSONL outputs.

## Recommended statistical use

- Main: use the 240 original cases as the confirmatory population and retain the frozen case-level Wilson intervals and Holm-adjusted paired comparisons.
- External: report the 40-pair cluster bootstrap as the primary uncertainty correction and the 10-template cluster bootstrap as a conservative sensitivity analysis.
- External pairwise claims: use the clustered sign-flip tests with Holm correction. Avoid fine-grained middle-model rankings that do not survive the template sensitivity analysis.
- Surface leakage: disclose the repeated-CV binary SAT/UNSAT result and the full five-way decision baseline together. The former detects construction signal; the latter shows that the signal is insufficient to solve the task.

## Contents

- `ARTICLE_RESULTS_HANDOFF.md`: interpretation and manuscript constraints.
- `paper_tables/`: exact article-ready CSV tables.
- `paper_figures/`: the External cluster-sensitivity forest plot.
- `aggregate_analysis/`: complete aggregate CSV outputs and sanitized input-hash manifests.
- `scripts/`: reproducible analysis and asset-building scripts.
- `VALIDATION_REPORT.md`: completed validation checks and the frozen-suite environment limitation.
- `requirements-analysis.txt`: dependencies for the added analysis scripts.
- `PACKAGE_MANIFEST.json`: SHA-256 and byte size for every packaged file.

The raw model outputs and datasets are intentionally not duplicated here; their filenames and SHA-256 hashes are recorded in the analysis manifests.
""",
        encoding="utf-8",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--main", required=True, type=Path)
    parser.add_argument("--repeatability", required=True, type=Path)
    parser.add_argument("--external-case", required=True, type=Path)
    parser.add_argument("--external-clustered", required=True, type=Path)
    parser.add_argument("--surface", required=True, type=Path)
    parser.add_argument("--main-input", required=True, nargs="+", type=Path)
    parser.add_argument("--repeatability-input", required=True, nargs="+", type=Path)
    parser.add_argument("--external-input", required=True, nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    tables = args.out / "paper_tables"
    figures = args.out / "paper_figures"
    aggregates = args.out / "aggregate_analysis"
    tables.mkdir(parents=True, exist_ok=True)
    figures.mkdir(parents=True, exist_ok=True)
    for name, source in (
        ("main", args.main),
        ("repeatability", args.repeatability),
        ("external_case_level", args.external_case),
        ("external_clustered", args.external_clustered),
        ("surface_baselines", args.surface),
    ):
        copy_analysis(source, aggregates / name)
    write_input_manifest(aggregates / "main", "Main aggregate analysis", args.main, args.main_input)
    write_input_manifest(
        aggregates / "repeatability",
        "Repeatability aggregate analysis",
        args.repeatability,
        args.repeatability_input,
    )
    write_input_manifest(
        aggregates / "external_case_level",
        "External case-level aggregate analysis",
        args.external_case,
        args.external_input,
    )
    shutil.copy2(
        args.external_clustered / "external_clustered_analysis_manifest.json",
        aggregates / "external_clustered" / "external_clustered_analysis_manifest.json",
    )
    shutil.copy2(
        args.surface / "surface_baseline_manifest.json",
        aggregates / "surface_baselines" / "surface_baseline_manifest.json",
    )

    code_dir = args.out / "scripts"
    code_dir.mkdir(parents=True, exist_ok=True)
    for script_name in (
        "analyze_external_clustered.py",
        "analyze_surface_baselines.py",
        "build_paper_assets.py",
    ):
        shutil.copy2(Path(__file__).with_name(script_name), code_dir / script_name)
    write_readme(args.out / "README.md")

    main_rows = main_performance(args.main, args.repeatability)
    decision_error_rows = decision_error_table(args.main)
    metamorphic_flip_rows = metamorphic_flip_table(args.main)
    external_rows = external_performance(args.external_case, args.external_clustered)
    baseline_rows = surface_baselines(args.surface, args.main)
    significant_rows = significant_template_pairs(args.external_clustered)
    write_csv(tables / "table_main_original_performance.csv", main_rows)
    write_csv(tables / "table_decision_error_decomposition.csv", decision_error_rows)
    write_csv(tables / "table_metamorphic_semantic_flip_rates.csv", metamorphic_flip_rows)
    write_csv(tables / "table_external_clustered_performance.csv", external_rows)
    write_csv(tables / "table_surface_baselines.csv", baseline_rows)
    write_csv(tables / "table_external_template_significant_pairs.csv", significant_rows)
    forest_plot(external_rows, figures)
    write_summary(args.out / "ARTICLE_RESULTS_HANDOFF.md", main_rows, external_rows, baseline_rows, significant_rows)

    files = sorted(
        path
        for path in args.out.rglob("*")
        if path.is_file() and path.name != "PACKAGE_MANIFEST.json"
    )
    manifest = {
        "package": "Alpha 8 IST readiness analyses and article assets",
        "files": [
            {"path": str(path.relative_to(args.out)), "bytes": path.stat().st_size, "sha256": sha256(path)}
            for path in files
        ],
    }
    (args.out / "PACKAGE_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Built paper assets in {args.out}")


if __name__ == "__main__":
    main()
