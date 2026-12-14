#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Execute Soil notebook code cells through the isolated Loam command.

Transport/test only: every evaluated source cell is Soil. No Python computes
geometry, kinematics or provider results.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
LOAM = "/usr/local/bin/loam"
COMMAND_ROOT = ROOT / ".scratch/engineering-provider/commands"
SPORE_ROOT = ROOT / ".scratch/engineering-provider/spores"
NOTEBOOKS = [
    "EngineeringLabSoil",
    "EngineeringLabLiveSoil",
    "EngineeringProviderLabSoil",
    "RoboticsLabSoil",
]


def evaluate(cells: list[str]) -> tuple[list[dict], str]:
    lines = [{"op": "attach", "session": "notebook"}]
    for index, source in enumerate(cells):
        lines.append({"op": "eval", "session": "notebook", "source": source})
    wire = "\n".join(json.dumps(line) for line in lines) + "\n"
    run = subprocess.run(
        [LOAM, "run", "--root", str(COMMAND_ROOT), "--root", str(SPORE_ROOT), "soil-engineering"],
        cwd=ROOT, input=wire, capture_output=True, text=True, timeout=300,
    )
    responses = [json.loads(line) for line in run.stdout.splitlines() if line.lstrip().startswith("{")]
    return responses, run.stdout + run.stderr


def main() -> int:
    log_dir = ROOT / "artifacts/journals-transmog-provider-1213/soil-notebooks"
    log_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    report = {"schema": "journals.soil-notebooks.qualification.v1", "notebooks": {}}
    for name in NOTEBOOKS:
        path = ROOT / "integrations/jupyter/journals" / f"{name}.ipynb"
        notebook = json.loads(path.read_text(encoding="utf-8"))
        cells = ["".join(cell.get("source", [])) for cell in notebook["cells"] if cell["cell_type"] == "code"]
        responses, stderr = evaluate(cells)
        errors = [item for item in responses if not item.get("ok")]
        log = "\n".join(json.dumps(item) for item in responses)
        (log_dir / f"{name}.jsonl").write_text(log + "\n", encoding="utf-8")
        if stderr:
            (log_dir / f"{name}.stderr.log").write_text(stderr, encoding="utf-8")
        report["notebooks"][name] = {
            "cells": len(cells),
            "responses": len(responses),
            "errors": len(errors),
            "ok": not errors,
        }
        if errors:
            failures += 1
        print(name, "cells", len(cells), "errors", len(errors))
    (log_dir / "qualification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
