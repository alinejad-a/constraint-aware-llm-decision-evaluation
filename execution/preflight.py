from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval.io_utils import file_sha256, load_jsonl, sha256_hex, source_tree_sha256


EXPECTED = {
    "code_version": "6.0.0-alpha8",
    "source_tree_sha256": "bb4d1d677ab01e7909a09197249d834dafc81db2f1671f41e0efa92528b81641",
    "protocol_sha256": "68f701c7885e9f481b17b37b980ac02b6823d2979584a57c7b4f78d877a77a82",
    "dataset_file_sha256": "03ee34559495981226c77c24c9a15a4b22672fbfe5e3e469365300d7dc90a4fb",
    "dataset_canonical_sha256": "d0d915e931362c1a4f048781028c7b6d6023b351e67d17c85c99f266bbf445f4",
    "case_count": 80,
    "ollama_version": "0.32.5",
}


def _get_json(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def run_preflight(model_key: str, skip_runtime: bool = False) -> dict[str, Any]:
    specs = json.loads((ROOT / "execution/model_specs.json").read_text(encoding="utf-8"))
    if model_key not in specs:
        raise ValueError(f"Unknown model key: {model_key}")
    spec = specs[model_key]
    dataset_path = ROOT / "data/external_validation_cases_runready.jsonl"
    protocol_path = ROOT / "EXTERNAL_VALIDATION_PROTOCOL.md"
    dataset_audit_path = ROOT / "data/external_validation_dataset_audit.json"
    human_audit_path = ROOT / "data/external_validation_human_review_audit.json"
    cases = load_jsonl(dataset_path)
    dataset_audit = json.loads(dataset_audit_path.read_text(encoding="utf-8"))
    human_audit = json.loads(human_audit_path.read_text(encoding="utf-8"))

    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, details: Any) -> None:
        checks.append({"name": name, "passed": bool(passed), "details": details})

    source_hash = source_tree_sha256(ROOT)
    protocol_hash = file_sha256(protocol_path)
    dataset_file_hash = file_sha256(dataset_path)
    dataset_canonical_hash = sha256_hex(cases)
    check("source_tree_frozen", source_hash == EXPECTED["source_tree_sha256"], source_hash)
    check("external_protocol_frozen", protocol_hash == EXPECTED["protocol_sha256"], protocol_hash)
    check("runready_file_frozen", dataset_file_hash == EXPECTED["dataset_file_sha256"], dataset_file_hash)
    check("runready_canonical_frozen", dataset_canonical_hash == EXPECTED["dataset_canonical_sha256"], dataset_canonical_hash)
    check("case_count", len(cases) == EXPECTED["case_count"], len(cases))
    check("unique_case_ids", len({case["case_id"] for case in cases}) == len(cases), len(cases))
    check("domain_balance", Counter(case["domain"] for case in cases) == Counter({
        "release_deployment": 20,
        "requirements_change": 20,
        "testing_qa": 20,
        "dependency_configuration": 20,
    }), dict(Counter(case["domain"] for case in cases)))
    check("sat_unsat_balance", Counter("UNSAT" if case["is_intended_unsat"] else "SAT" for case in cases) == Counter({"SAT": 40, "UNSAT": 40}), dict(Counter("UNSAT" if case["is_intended_unsat"] else "SAT" for case in cases)))
    check("dataset_audit_passed", dataset_audit.get("overall_pass") is True, dataset_audit.get("overall_pass"))
    check("human_review_passed", human_audit.get("overall_pass") is True, human_audit.get("overall_pass"))

    if not skip_runtime and spec["provider"] == "ollama_native":
        try:
            version = _get_json("http://localhost:11434/api/version").get("version")
            tags = _get_json("http://localhost:11434/api/tags").get("models", [])
            match = next((item for item in tags if item.get("name") == spec["model"] or item.get("model") == spec["model"]), None)
            check("ollama_version", version == EXPECTED["ollama_version"], version)
            check("ollama_model_present", match is not None, spec["model"])
            check("ollama_model_digest", bool(match) and match.get("digest") == spec["expected_digest"], None if match is None else match.get("digest"))
        except Exception as exc:
            check("ollama_runtime_reachable", False, f"{type(exc).__name__}: {exc}")
    elif not skip_runtime:
        check("openai_api_key_present", bool(os.environ.get("OPENAI_API_KEY")), "set" if os.environ.get("OPENAI_API_KEY") else "unset")

    result = {
        "model_key": model_key,
        "model": spec["model"],
        "runtime_check_skipped": skip_runtime,
        "checks": checks,
        "overall_pass": all(item["passed"] for item in checks),
    }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Preflight the frozen Alpha 8 external-validation run.")
    parser.add_argument("--model-key", required=True)
    parser.add_argument("--skip-runtime", action="store_true")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    result = run_preflight(args.model_key, skip_runtime=args.skip_runtime)
    if args.out:
        path = Path(args.out)
        if not path.is_absolute():
            path = ROOT / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if not result["overall_pass"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
