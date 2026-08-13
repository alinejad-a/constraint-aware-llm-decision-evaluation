from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval import __version__
from constraint_eval.io_utils import dependency_versions, file_sha256, source_tree_sha256
from scripts.capture_environment import hardware_metadata


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture non-secret OpenAI model and SDK metadata.")
    parser.add_argument("--models", required=True, help="Comma-separated OpenAI model IDs")
    parser.add_argument("--api-key-env", default="OPENAI_API_KEY")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    api_key = os.getenv(args.api_key_env)
    if not api_key:
        raise SystemExit(f"Environment variable {args.api_key_env} is not set")

    try:
        import openai
        from openai import OpenAI
    except ImportError as exc:
        raise SystemExit("Install requirements first: pip install -r requirements.txt") from exc

    client = OpenAI(api_key=api_key, max_retries=0)
    rows = []
    for model_id in [x.strip() for x in args.models.split(",") if x.strip()]:
        item = client.models.retrieve(model_id)
        if hasattr(item, "model_dump"):
            payload = item.model_dump()
        else:
            payload = {
                "id": getattr(item, "id", model_id),
                "created": getattr(item, "created", None),
                "owned_by": getattr(item, "owned_by", None),
            }
        rows.append(payload)

    output = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "code_version": __version__,
        "source_tree_sha256": source_tree_sha256(ROOT),
        "analysis_protocol_sha256": file_sha256(ROOT / "ANALYSIS_PROTOCOL.md"),
        "external_validation_protocol_sha256": file_sha256(ROOT / "EXTERNAL_VALIDATION_PROTOCOL.md"),
        "python_version": sys.version,
        "dependency_versions": dependency_versions(["openai", "numpy", "pandas", "matplotlib", "scipy", "jsonschema"]),
        "platform": platform.platform(),
        "hardware": hardware_metadata(),
        "openai_sdk_version": getattr(openai, "__version__", None),
        "api_key_env_name": args.api_key_env,
        "models": rows,
        "note": "No API key or authorization header is stored in this file.",
    }
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
