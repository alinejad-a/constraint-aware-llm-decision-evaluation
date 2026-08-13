from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval import __version__
from constraint_eval.io_utils import dependency_versions, file_sha256, source_tree_sha256


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture the exact Python environment used for a run.")
    parser.add_argument("--out", default="results/python_environment.json")
    parser.add_argument("--freeze-out", default="results/pip_freeze.txt")
    args = parser.parse_args()
    freeze = subprocess.check_output([sys.executable, "-m", "pip", "freeze", "--all"], text=True)
    out = Path(args.out)
    freeze_out = Path(args.freeze_out)
    if not out.is_absolute():
        out = ROOT / out
    if not freeze_out.is_absolute():
        freeze_out = ROOT / freeze_out
    out.parent.mkdir(parents=True, exist_ok=True)
    freeze_out.parent.mkdir(parents=True, exist_ok=True)
    freeze_out.write_text(freeze, encoding="utf-8")
    payload = {
        "captured_utc": datetime.now(timezone.utc).isoformat(),
        "code_version": __version__,
        "source_tree_sha256": source_tree_sha256(ROOT),
        "analysis_protocol_sha256": file_sha256(ROOT / "ANALYSIS_PROTOCOL.md"),
        "external_validation_protocol_sha256": file_sha256(ROOT / "EXTERNAL_VALIDATION_PROTOCOL.md"),
        "python_executable": sys.executable,
        "python_version": sys.version,
        "dependency_versions": dependency_versions(["openai", "numpy", "pandas", "matplotlib", "scipy", "jsonschema"]),
        "pip_freeze_file": str(freeze_out),
    }
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(out)
    print(freeze_out)


if __name__ == "__main__":
    main()
