from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval import __version__
from constraint_eval.io_utils import file_sha256, load_jsonl, sha256_hex, source_tree_sha256


def _read_json(path: Path) -> Dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return obj


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a reproducible study-freeze record.")
    parser.add_argument("--out", default="STUDY_FREEZE.json")
    parser.add_argument("--dataset", default="data/article_cases.jsonl")
    parser.add_argument("--analysis-protocol", default="ANALYSIS_PROTOCOL.md")
    parser.add_argument("--external-validation-protocol", default="EXTERNAL_VALIDATION_PROTOCOL.md")
    parser.add_argument("--environment-files", nargs="*", default=[])
    args = parser.parse_args()

    def resolve(value: str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else ROOT / path

    dataset_path = resolve(args.dataset)
    analysis_protocol = resolve(args.analysis_protocol)
    external_protocol = resolve(args.external_validation_protocol)
    smoke_ids = ROOT / "data" / "smoke_12_case_ids.txt"
    repeat_ids = ROOT / "data" / "repeatability_60_case_ids.txt"

    environments = []
    for value in args.environment_files:
        path = resolve(value)
        env = _read_json(path)
        environments.append({
            "path": str(path),
            "sha256": file_sha256(path),
            "metadata": env,
        })

    cases = load_jsonl(dataset_path)
    record = {
        "freeze_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "code_version": __version__,
        "source_tree_sha256": source_tree_sha256(ROOT),
        "dataset": {
            "path": str(dataset_path),
            "case_count": len(cases),
            "canonical_sha256": sha256_hex(cases),
            "file_sha256": file_sha256(dataset_path),
        },
        "analysis_protocol": {
            "path": str(analysis_protocol),
            "sha256": file_sha256(analysis_protocol),
        },
        "external_validation_protocol": {
            "path": str(external_protocol),
            "sha256": file_sha256(external_protocol),
        },
        "fixed_subsets": {
            "smoke_12_case_ids_sha256": file_sha256(smoke_ids),
            "repeatability_60_case_ids_sha256": file_sha256(repeat_ids),
        },
        "model_environments": environments,
    }

    out_path = resolve(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    print(out_path)


if __name__ == "__main__":
    main()
