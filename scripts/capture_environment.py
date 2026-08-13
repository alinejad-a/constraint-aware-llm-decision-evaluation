from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval import __version__
from constraint_eval.io_utils import dependency_versions, file_sha256, source_tree_sha256


def fetch_json(url: str) -> Dict[str, Any]:
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _command_output(*args: str) -> str | None:
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=15).strip()
    except Exception:
        return None


def hardware_metadata() -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
    }
    if sys.platform == "darwin":
        mem = _command_output("sysctl", "-n", "hw.memsize")
        chip = _command_output("sysctl", "-n", "machdep.cpu.brand_string")
        model = _command_output("sysctl", "-n", "hw.model")
        if mem and mem.isdigit():
            result["unified_memory_bytes"] = int(mem)
            result["unified_memory_gib"] = round(int(mem) / (1024 ** 3), 2)
        if chip:
            result["chip"] = chip
        if model:
            result["hardware_model"] = model
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture reproducibility metadata for Ollama runs.")
    parser.add_argument("--base-url", default="http://localhost:11434")
    parser.add_argument("--models", required=True)
    parser.add_argument("--out", default="results/environment.json")
    args = parser.parse_args()
    root = args.base_url.rstrip("/")
    requested = {item.strip() for item in args.models.split(",") if item.strip()}
    version = fetch_json(root + "/api/version")
    tags = fetch_json(root + "/api/tags")
    selected = []
    for model in tags.get("models") or []:
        names = {str(model.get("name")), str(model.get("model"))}
        if requested & names:
            selected.append(model)
    result = {
        "captured_utc": datetime.now(timezone.utc).isoformat(),
        "code_version": __version__,
        "source_tree_sha256": source_tree_sha256(ROOT),
        "analysis_protocol_sha256": file_sha256(ROOT / "ANALYSIS_PROTOCOL.md"),
        "external_validation_protocol_sha256": file_sha256(ROOT / "EXTERNAL_VALIDATION_PROTOCOL.md"),
        "python": sys.version,
        "dependency_versions": dependency_versions(["openai", "numpy", "pandas", "matplotlib", "scipy", "jsonschema"]),
        "hardware": hardware_metadata(),
        "ollama_version": version,
        "requested_models": sorted(requested),
        "matched_models": selected,
        "missing_models": sorted(requested - {str(m.get("name")) for m in selected} - {str(m.get("model")) for m in selected}),
    }
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Environment metadata written to {out}")


if __name__ == "__main__":
    main()
