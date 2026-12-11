#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Deploy selected canonical Journal sources without clobbering dirty edits.

Only a notebook whose deployed bytes still match the catalog's recorded
``executed_sha256`` is replaced. Any other file is refused and reported, because
it may contain a user edit or a newer receipt that this script does not own.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = Path("/home/ajmwagar/swiss-watch/jupyter-preview/root")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--only", action="append", required=True)
    parser.add_argument("--catalog", type=Path, default=HERE / "catalog.json")
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    catalog = json.loads(args.catalog.read_text())
    wanted = set(args.only)
    receipt = {
        "schema": "soil.journals.deploy-sources.v1",
        "root": str(root),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "deployed": [],
        "preserved": [],
        "refused": [],
    }
    for item in catalog.get("journals", []):
        if item.get("id") not in wanted:
            continue
        source = HERE.parents[2] / item["source"]
        target = root / item["executed"]
        expected = item.get("executed_sha256")
        current = digest(target) if target.exists() else None
        if current is not None and expected and current != expected:
            receipt["refused"].append({
                "id": item["id"], "path": str(target), "reason": "deployed bytes differ from catalog; refusing to overwrite",
                "current_sha256": current, "expected_sha256": expected,
            })
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        os.chmod(target, 0o644)
        receipt["deployed"].append({
            "id": item["id"], "path": str(target), "source": str(source),
            "sha256": digest(target), "previous_sha256": current,
        })
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0 if not receipt["refused"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
