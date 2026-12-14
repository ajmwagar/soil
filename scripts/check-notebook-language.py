#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""CI gate: shipped notebooks must be Soil unless explicitly allowlisted."""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
JOURNALS = ROOT / "integrations/jupyter/journals"
POLICY = JOURNALS / "notebook-languages.json"
PYTHON_MARKERS = (
    "import ", "from ", "def ", "class ", "print(", "subprocess", "pathlib",
    "ipywidgets", "IPython", "json.", "sys.", "os.", "await ", "async def",
)


def classify(source: str) -> str:
    text = source.lstrip()
    if not text:
        return "empty"
    if text.startswith("(") or text.startswith(";"):
        return "soil"
    if any(marker in text for marker in PYTHON_MARKERS):
        return "python"
    return "other"


def main() -> int:
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    migrated = set(policy.get("migrated_soil") or [])
    allowed = policy.get("allowed_python") or {}
    errors = []
    report = {"schema": "soil.jupyter.notebook-language-report.v1", "notebooks": {}, "python": [], "soil": []}
    for path in sorted(JOURNALS.glob("*.ipynb")):
        notebook = json.loads(path.read_text(encoding="utf-8"))
        kernel = (notebook.get("metadata", {}).get("kernelspec", {}) or {}).get("language", "unknown")
        code_cells = [c for c in notebook.get("cells", []) if c.get("cell_type") == "code"]
        counts = {"soil": 0, "python": 0, "other": 0, "empty": 0}
        for cell in code_cells:
            counts[classify("".join(cell.get("source", [])))] += 1
        item = {"kernel_language": kernel, "code_cells": len(code_cells), **counts}
        report["notebooks"][path.name] = item
        if path.name in migrated:
            if kernel != "soil":
                errors.append(f"{path.name}: migrated notebook kernel language is {kernel!r}, not soil")
            if counts["python"] or counts["other"]:
                errors.append(f"{path.name}: migrated notebook has {counts['python']} Python and {counts['other']} other code cells")
            report["soil"].append(path.name)
        elif counts["python"] or kernel == "python":
            report["python"].append(path.name)
            if path.name not in allowed:
                errors.append(f"{path.name}: Python notebook is not in the explicit allowlist")
    if errors:
        for error in errors:
            print("FAIL", error)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"OK {len(report['soil'])} migrated Soil notebooks; {len(report['python'])} explicitly allowed Python notebooks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
