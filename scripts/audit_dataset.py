from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval.dataset import audit_dataset
from constraint_eval.io_utils import load_jsonl


def main() -> None:
    parser = argparse.ArgumentParser(description="Run mandatory shortcut and construct-validity audits.")
    parser.add_argument("--dataset", default="data/article_cases.jsonl")
    parser.add_argument("--out", default="data/article_cases_audit.json")
    args = parser.parse_args()
    dataset = Path(args.dataset)
    if not dataset.is_absolute():
        dataset = ROOT / dataset
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    result = audit_dataset(load_jsonl(dataset), raise_on_error=False)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"overall_pass": result["overall_pass"], "out": str(out)}, indent=2))
    if not result["overall_pass"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
