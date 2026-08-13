from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

SENSITIVE_HEADER_KEYS = {"openai-organization", "openai-project", "authorization"}


def sanitize(value):
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if str(key).lower() in SENSITIVE_HEADER_KEYS:
                continue
            result[key] = sanitize(item)
        return result
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a public-safe copy of an exported JSONL run.")
    parser.add_argument("--input", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    source = Path(args.input)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("r", encoding="utf-8") as src, target.open("w", encoding="utf-8") as dst:
        for line in src:
            if not line.strip():
                continue
            dst.write(json.dumps(sanitize(json.loads(line)), ensure_ascii=False, sort_keys=True) + "\n")
    print(target)


if __name__ == "__main__":
    main()
