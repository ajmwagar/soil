#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Static CI gate for the published Journal catalog and landing files.

This does not execute notebooks. The live kernel qualification is the separate
``qualify.py`` runner and needs the deployed Jupyter root. This gate catches
missing sources, stale hashes, missing cell IDs and a broken landing layout on
every change.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
REQUIRED_LANDING = [
    "landing/README.md",
    "landing/GETTING-STARTED.md",
    "landing/ANALYSIS.md",
    "landing/LIBRARIES-AND-DEVELOPMENT.md",
    "landing/EXPERIMENTS.md",
    "landing/ARCHIVE.md",
    "GettingStarted.ipynb",
    "qualify.py",
    "curate.py",
]


def digest(path: pathlib.Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            value.update(chunk)
    return value.hexdigest()


def notebook_cells(path: pathlib.Path) -> list[str]:
    document = json.loads(path.read_text())
    return [cell.get("id") for cell in document.get("cells", [])]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=pathlib.Path, default=HERE / "catalog.json")
    parser.add_argument("--root", type=pathlib.Path, default=None, help="optional deployed Jupyter root to verify executed hashes")
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text())
    errors = []
    if catalog.get("schema") != "soil.jupyter.journals.v1":
        errors.append("unexpected catalog schema")
    for relative in REQUIRED_LANDING:
        if not (HERE / relative).exists():
            errors.append(f"missing landing file: {relative}")
    seen = set()
    for item in catalog.get("journals", []):
        journal_id = item.get("id")
        if not journal_id:
            errors.append("journal without id")
            continue
        if journal_id in seen:
            errors.append(f"duplicate journal id: {journal_id}")
        seen.add(journal_id)
        source = item.get("source")
        if source and not source.startswith("/"):
            source_path = (HERE.parents[2] / source) if source.startswith("integrations/") else (HERE / source)
            if not source_path.exists():
                errors.append(f"{journal_id}: missing source {source}")
            elif item.get("source_sha256") and digest(source_path) != item["source_sha256"]:
                errors.append(f"{journal_id}: source hash mismatch")
            elif item.get("cell_ids"):
                actual = notebook_cells(source_path)
                if actual != item["cell_ids"]:
                    errors.append(f"{journal_id}: source cell ids {actual} != catalog {item['cell_ids']}")
        elif source and not pathlib.Path(source).exists():
            errors.append(f"{journal_id}: missing absolute source {source}")
        executed = item.get("executed")
        if args.root and executed:
            executed_path = args.root / executed
            if not executed_path.exists():
                errors.append(f"{journal_id}: missing deployed notebook {executed}")
            elif item.get("executed_sha256") and digest(executed_path) != item["executed_sha256"]:
                errors.append(f"{journal_id}: deployed hash mismatch")
    if errors:
        for error in errors:
            print(f"FAIL {error}")
        return 1
    print(f"OK {len(seen)} journals, {len(REQUIRED_LANDING)} landing files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
