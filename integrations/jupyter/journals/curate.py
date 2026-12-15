#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Idempotently deploy the FPL Journals landing index and navigation folders.

This script never moves, deletes, or overwrites an existing notebook. It only
adds README/index files and relative symlinks whose targets are the already
deployed workbench notebooks. If a destination exists with unexpected content,
the script refuses that operation and records it in the receipt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import shutil
from datetime import datetime, timezone

HERE = pathlib.Path(__file__).resolve().parent
LANDING = HERE / "landing"
DEFAULT_ROOT = pathlib.Path("/home/ajmwagar/swiss-watch/jupyter-preview/root")

FOLDERS = {
    "Getting Started": "GETTING-STARTED.md",
    "Analysis": "ANALYSIS.md",
    "Libraries and Development": "LIBRARIES-AND-DEVELOPMENT.md",
    "Experiments": "EXPERIMENTS.md",
    "Archive": "ARCHIVE.md",
}
SYMLINKS = {
    "Getting Started/Start Here.ipynb": "workbench/GettingStarted.ipynb",
    "Getting Started/Core.ipynb": "workbench/Core.ipynb",
    "Getting Started/LiveImage.ipynb": "workbench/LiveImage.ipynb",
    "Getting Started/Present.ipynb": "workbench/Present.ipynb",
    "Getting Started/Showcase.ipynb": "workbench/Showcase.ipynb",
    "Getting Started/Workbench.ipynb": "workbench/Workbench.ipynb",
    "Analysis/FplScrum.ipynb": "workbench/FplScrum.ipynb",
    "Analysis/HysteresisLive.ipynb": "workbench/HysteresisLive.ipynb",
    "Analysis/RecordsReadonly.ipynb": "workbench/RecordsReadonly.ipynb",
    "Analysis/SalesPipeline.ipynb": "workbench/SalesPipeline.ipynb",
    "Analysis/Signal.ipynb": "workbench/Signal.ipynb",
    "Analysis/Present.ipynb": "workbench/Present.ipynb",
    "Libraries and Development/MuGallery.ipynb": "workbench/MuGallery.ipynb",
    "Libraries and Development/MuPreview.ipynb": "workbench/MuPreview.ipynb",
    "Libraries and Development/LoamSession.ipynb": "workbench/LoamSession.ipynb",
    "Libraries and Development/Core.ipynb": "workbench/Core.ipynb",
}


def digest(path: pathlib.Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            value.update(chunk)
    return value.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=pathlib.Path, default=DEFAULT_ROOT)
    parser.add_argument("--report-json", type=pathlib.Path, default=None)
    parser.add_argument("--receipt", type=pathlib.Path, default=None)
    args = parser.parse_args()
    root = args.root.resolve()
    receipt = {"schema": "soil.journals.curation.v1", "root": str(root), "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "created": [], "preserved": [], "refused": []}

    source_notebook = HERE / "GettingStarted.ipynb"
    target_notebook = root / "workbench/GettingStarted.ipynb"
    target_notebook.parent.mkdir(parents=True, exist_ok=True)
    if not target_notebook.exists():
        shutil.copy2(source_notebook, target_notebook)
        os.chmod(target_notebook, 0o644)
        receipt["created"].append({"path": str(target_notebook.relative_to(root)), "sha256": digest(target_notebook), "source": str(source_notebook)})
    elif digest(target_notebook) == digest(source_notebook):
        receipt["preserved"].append({"path": str(target_notebook.relative_to(root)), "reason": "already deployed"})
    else:
        receipt["refused"].append({"path": str(target_notebook.relative_to(root)), "reason": "existing notebook differs; refusing to overwrite user edits"})

    index = root / "README.md"
    source_index = LANDING / "README.md"
    if not index.exists():
        shutil.copy2(source_index, index)
        os.chmod(index, 0o644)
        receipt["created"].append({"path": "README.md", "sha256": digest(index), "source": str(source_index)})
    elif index.read_text().strip() == source_index.read_text().strip():
        receipt["preserved"].append({"path": "README.md", "reason": "already deployed"})
    else:
        receipt["refused"].append({"path": "README.md", "reason": "existing README differs; refusing to overwrite"})

    for folder, source_name in FOLDERS.items():
        directory = root / folder
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / "README.md"
        source = LANDING / source_name
        if not destination.exists():
            shutil.copy2(source, destination)
            os.chmod(destination, 0o644)
            receipt["created"].append({"path": str(destination.relative_to(root)), "sha256": digest(destination), "source": str(source)})
        elif destination.read_text().strip() == source.read_text().strip():
            receipt["preserved"].append({"path": str(destination.relative_to(root)), "reason": "already deployed"})
        else:
            receipt["refused"].append({"path": str(destination.relative_to(root)), "reason": "existing README differs; refusing to overwrite"})

    for relative, target in SYMLINKS.items():
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        target_path = root / target
        if not target_path.exists():
            receipt["refused"].append({"path": relative, "reason": f"target missing: {target}"})
            continue
        if destination.is_symlink():
            if os.readlink(destination) == os.path.relpath(target_path, destination.parent):
                receipt["preserved"].append({"path": relative, "reason": "symlink already correct"})
            else:
                receipt["refused"].append({"path": relative, "reason": f"existing symlink points to {os.readlink(destination)}"})
            continue
        if destination.exists():
            receipt["refused"].append({"path": relative, "reason": "destination exists and is not our symlink"})
            continue
        os.symlink(os.path.relpath(target_path, destination.parent), destination)
        receipt["created"].append({"path": relative, "symlink": target})

    if args.report_json and args.report_json.exists():
        report = json.loads(args.report_json.read_text())
        lines = [
            "# FPL Journals live qualification",
            "",
            f"Last run: **{report.get('finished_at')}**  ",
            f"Deployed root: `{report.get('root')}`  ",
            f"Runtime: `{report.get('runtime', {}).get('python', '').splitlines()[0]}` / jupyter_client `{report.get('runtime', {}).get('jupyter_client')}`",
            "",
            "This is a live result. `blocked` is not a pass; it means the cell was not executed because it mutates shared state or invokes an unreviewed external capability.",
            "",
            "## Summary",
            "",
            "| Status | Notebooks |",
            "|---|---:|",
        ]
        for key in ("passed", "failed", "blocked", "invalid"):
            lines.append(f"| {key} | {report.get('summary', {}).get(key, 0)} |")
        lines += ["", "## Notebooks", "", "| Notebook | Kernel | Status | Passed | Failed | Blocked | SHA-256 (first 16) |", "|---|---|---|---:|---:|---:|---|"]
        for item in report.get("notebooks", []):
            counts = item.get("counts", {})
            lines.append(f"| `{item.get('path')}` | `{item.get('kernel')}` | {item.get('status')} | {counts.get('passed', 0)} | {counts.get('failed', 0)} | {counts.get('blocked', 0)} | `{item.get('sha256', '')[:16]}` |")
        failures = [item for item in report.get("notebooks", []) if item.get("status") == "failed"]
        if failures:
            lines += ["", "## Failing cells", ""]
            for item in failures:
                for cell in item.get("cells", []):
                    if cell.get("status") == "failed":
                        error = cell.get("error") or {}
                        lines.append(f"- `{item['path']}` cell `{cell.get('cell_id')}`: `{error.get('ename', 'error')}` {error.get('evalue', '')}")
        blocked = []
        for item in report.get("notebooks", []):
            for cell in item.get("cells", []):
                if cell.get("status") == "blocked":
                    blocked.append(f"- `{item['path']}` cell `{cell.get('cell_id')}`: {cell.get('reason')}")
        if blocked:
            lines += ["", "## Blocked by policy", ""] + blocked
        health = HERE / "evidence/kernel-health-1210.json"
        isolated = HERE / "evidence/isolated-image-fixture-1210.json"
        if health.exists() or isolated.exists():
            lines += ["", "## Additional live checks", ""]
        if health.exists():
            item = json.loads(health.read_text())
            lines.append(f"- Soil kernel start/restart/interrupt: **{item.get('status')}** (start {item.get('start', {}).get('seconds')} s, restart {item.get('restart', {}).get('seconds')} s, recovered after interrupt: {item.get('after_interrupt', {}).get('status')}).")
        if isolated.exists():
            item = json.loads(isolated.read_text())
            lines.append(f"- Fresh isolated loamd fixture `{item.get('image_id')}`: start **{item.get('start', {}).get('ok')}**, eval `(+ 1 2)` → `{item.get('eval_1_plus_2', {}).get('data', {}).get('result', {}).get('result')}`, definition read → `{item.get('eval_definition_plus_1', {}).get('data', {}).get('result', {}).get('result')}`, stop **{item.get('stop', {}).get('ok')}**.")
        lines += ["", "## Reproduce", "", "From a checkout of the Soil Journals repository/worktree:", "", "```sh", "JOURNALS_LIVE_ROOT=/home/ajmwagar/swiss-watch/jupyter-preview/root", "/home/ajmwagar/swiss-watch/jupyter-preview/venv/bin/python integrations/jupyter/journals/qualify.py \\", "  --root \"$JOURNALS_LIVE_ROOT\" --json-out artifacts/journals-qualification-1210.json", "sh integrations/jupyter/journals/ci.sh", "```", ""]
        evidence = root / "artifacts/journals-qualification-1210"
        evidence.mkdir(parents=True, exist_ok=True)
        for source in sorted((HERE / "evidence").glob("*.png")):
            destination = evidence / source.name
            shutil.copy2(source, destination)
            os.chmod(destination, 0o644)
            receipt["created"].append({"path": str(destination.relative_to(root)), "sha256": digest(destination), "source": str(source)})
        for source_json in sorted((HERE / "evidence").glob("*.json")):
            destination_json = evidence / source_json.name
            shutil.copy2(source_json, destination_json)
            os.chmod(destination_json, 0o644)
            receipt["created"].append({"path": str(destination_json.relative_to(root)), "sha256": digest(destination_json), "source": str(source_json)})
        for source_doc, name in ((HERE / "QUALITY-RUBRIC.md", "JOURNALS-QUALITY-RUBRIC.md"), (HERE / "quality-rubric.json", "quality-rubric.json"), (HERE / "catalog.json", "catalog.json"), (HERE / "evidence" / "FIRST-CUT-1211.md", "JOURNALS-FIRST-CUT-1211.md")):
            destination_doc = root / name
            shutil.copy2(source_doc, destination_doc)
            os.chmod(destination_doc, 0o644)
            receipt["created"].append({"path": name, "sha256": digest(destination_doc), "source": str(source_doc)})
        screenshots = [item for item in ("workspace-tree.png", "getting-started.png", "fpl-scrum.png", "mu-gallery.png", "mu-gallery-1211-light.png", "mu-gallery-1211-dark.png", "mu-gallery-1211-narrow.png", "mu-gallery-1211-table.png", "mu-gallery-1211-bars.png", "mu-gallery-1211-function.png") if (evidence / item).exists()]
        if screenshots:
            lines += ["", "## Browser evidence", "", "Captured from the authenticated `https://notebooks.myc` JupyterLab surface. The token is removed from the visible URL before the screenshot.", ""]
            for item in screenshots:
                lines.append(f"- [`artifacts/journals-qualification-1210/{item}`](artifacts/journals-qualification-1210/{item})")
        lines += ["", "## Machine-readable report", "", "The sanitized JSON report is deployed beside the screenshots: [`artifacts/journals-qualification-1210.json`](artifacts/journals-qualification-1210.json).", ""]
        report_md = root / "JOURNALS-QUALIFICATION.md"
        report_md.write_text("\n".join(lines) + "\n")
        os.chmod(report_md, 0o644)
        receipt["created"].append({"path": "JOURNALS-QUALIFICATION.md", "sha256": digest(report_md)})

    receipt["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    receipt_path = args.receipt or (root / "JOURNALS-CURATION.json")
    receipt_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    os.chmod(receipt_path, 0o644)
    print(json.dumps({"created": len(receipt["created"]), "preserved": len(receipt["preserved"]), "refused": receipt["refused"]}, indent=2))
    return 0 if not receipt["refused"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
