from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval.dataset import CONSTRAINT_TYPES, DATASET_VERSION, audit_dataset, generate_balanced_dataset
from constraint_eval.io_utils import sha256_hex, write_jsonl


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the shortcut-resistant controlled benchmark.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--per-stratum", type=int, default=10)
    parser.add_argument("--out", default="data/article_cases.jsonl")
    args = parser.parse_args()

    cases = generate_balanced_dataset(seed=args.seed, per_stratum=args.per_stratum)
    audit = audit_dataset(cases, raise_on_error=True)
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    write_jsonl(out_path, cases)

    overview_path = out_path.with_suffix(".csv")
    with overview_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "case_id", "domain", "complexity_level", "constraint_load",
            "is_intended_unsat", "satisfiability_subtype", "unsat_mechanism",
            "expected_choice", "expected_option_id", "valid_choice_count",
            "target_global_utility_rank", "hard_negative_count", "constraint_count",
            "constraint_types",
        ])
        writer.writeheader()
        for case in cases:
            generation = case["generation"]
            writer.writerow({
                "case_id": case["case_id"],
                "domain": case["domain"],
                "complexity_level": case["complexity_level"],
                "constraint_load": generation.get("constraint_load"),
                "is_intended_unsat": case["is_intended_unsat"],
                "satisfiability_subtype": generation.get("satisfiability_subtype"),
                "unsat_mechanism": generation.get("unsat_mechanism"),
                "expected_choice": case["oracle"]["expected_choice"],
                "expected_option_id": case["oracle"]["expected_option_id"],
                "valid_choice_count": len(case["oracle"]["valid_choices"]),
                "target_global_utility_rank": generation.get("target_global_utility_rank"),
                "hard_negative_count": len(generation.get("hard_negative_labels") or []),
                "constraint_count": len(case["constraints"]),
                "constraint_types": "|".join(c["type"] for c in case["constraints"]),
            })

    sat = [case for case in cases if not case["is_intended_unsat"]]
    type_counts = Counter(c["type"] for case in cases for c in case["constraints"])
    manifest = {
        "dataset_version": DATASET_VERSION,
        "seed": args.seed,
        "per_stratum": args.per_stratum,
        "case_count": len(cases),
        "sha256": sha256_hex(cases),
        "constraint_type_counts": {kind: type_counts.get(kind, 0) for kind in CONSTRAINT_TYPES},
        "sat_expected_label_counts": dict(Counter(case["oracle"]["expected_choice"] for case in sat)),
        "sat_valid_choice_count_distribution": dict(Counter(len(case["oracle"]["valid_choices"]) for case in sat)),
        "sat_global_utility_rank_distribution": dict(Counter(case["generation"]["target_global_utility_rank"] for case in sat)),
        "unsat_subtype_distribution": dict(Counter(case["generation"]["satisfiability_subtype"] for case in cases if case["is_intended_unsat"])),
        "label_assignment_design": "counterbalanced-with-label-rotation",
        "utility_rank_design": "rank-1/2/3/4 balanced across SAT cases",
        "case_id_design": "opaque-hash-identifiers-with-shuffled-row-order",
        "canonical_option_ids": ["O1", "O2", "O3", "O4"],
        "audit_overall_pass": audit["overall_pass"],
        "baseline_metrics": audit["baselines"],
    }
    manifest_path = out_path.with_name(out_path.stem + "_manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    audit_path = out_path.with_name(out_path.stem + "_audit.json")
    audit_path.write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {len(cases)} cases: {out_path}")
    print(f"Overview: {overview_path}")
    print(f"Manifest: {manifest_path}")
    print(f"Audit: {audit_path}")


if __name__ == "__main__":
    main()
