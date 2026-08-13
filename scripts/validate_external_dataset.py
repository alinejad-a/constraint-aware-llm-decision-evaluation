from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval.external_validation import audit_external_dataset, prepare_external_cases
from constraint_eval.io_utils import load_jsonl, write_jsonl


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate the external software-engineering dataset.")
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--expected-count", type=int, default=80)
    parser.add_argument("--out", default="results/external_validation_dataset_audit.json")
    parser.add_argument("--normalized-out", default=None, help="Optional run-ready JSONL written only after a passing audit.")
    args = parser.parse_args()

    dataset_path = Path(args.dataset)
    if not dataset_path.is_absolute():
        dataset_path = ROOT / dataset_path
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path

    cases = load_jsonl(dataset_path)
    audit = audit_external_dataset(cases, expected_count=args.expected_count)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"overall_pass": audit["overall_pass"], "case_count": audit["case_count"]}, indent=2))
    if not audit["overall_pass"]:
        raise SystemExit(2)
    if args.normalized_out:
        normalized_path = Path(args.normalized_out)
        if not normalized_path.is_absolute():
            normalized_path = ROOT / normalized_path
        write_jsonl(normalized_path, prepare_external_cases(cases))
        print(normalized_path)


if __name__ == "__main__":
    main()
