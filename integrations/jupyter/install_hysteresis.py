#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Install the read-only Hysteresis Desktop/Project Journal kernelspec."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = Path("/home/ajmwagar/swiss-watch/jupyter-preview/venv/share/jupyter/kernels")
SOURCES = ("hysteresis_kernel.py", "hysteresis_launch.py", "mu_present.py")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_write(path: Path, data: bytes, mode: int) -> None:
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kernelspec-root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--name", default="soil-hysteresis-readonly")
    parser.add_argument("--display-name", default="Soil Hysteresis · read-only FPL Desktop/Projects")
    parser.add_argument("--python", default="/home/ajmwagar/swiss-watch/jupyter-preview/venv/bin/python")
    parser.add_argument("--records-root", default="/home/ajmwagar/.local/share/fungos/records")
    parser.add_argument("--book", default="fpl/avery/marbles")
    parser.add_argument("--soil-repl", default="/home/ajmwagar/work/soil-cas-control/target/release/soil-repl")
    parser.add_argument("--prelude", default="/home/ajmwagar/src/fungOS/soil/crates/soil-lang/stdlib/prelude.soil")
    parser.add_argument("--records-binding", default="/home/ajmwagar/src/fungOS/soil/crates/soil-lang/bindings/soil-records.soil")
    parser.add_argument("--receipt", type=Path, default=None)
    args = parser.parse_args()
    root = args.kernelspec_root.resolve()
    spec = root / args.name
    spec.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    receipt = {"schema": "soil.jupyter.hysteresis-install.v1", "kernelspec": str(spec),
               "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "backups": [], "files": {}, "image_mutation": False, "writes": False}
    for name in SOURCES:
        source, target = HERE / name, spec / name
        if target.exists():
            backup = spec / f"{name}.bak-hysteresis-{stamp}"
            shutil.copy2(target, backup)
            receipt["backups"].append(str(backup))
        shutil.copy2(source, target)
        os.chmod(target, 0o644)
        receipt["files"][name] = digest(target)
    kernel = {
        "argv": [args.python, "{resource_dir}/hysteresis_launch.py", "-f", "{connection_file}"],
        "display_name": args.display_name,
        "language": "soil",
        "env": {
            "HYSTERESIS_RECORDS_ROOT": args.records_root,
            "HYSTERESIS_RECORDS_BOOK": args.book,
            "HYSTERESIS_SOIL_REPL": args.soil_repl,
            "HYSTERESIS_SOIL_PRELUDE": args.prelude,
            "HYSTERESIS_SOIL_RECORDS_BINDING": args.records_binding,
            "HYSTERESIS_CACHE_TTL_MS": "15000",
            "HYSTERESIS_PAGE_LIMIT": "4096",
            "HYSTERESIS_MAX_PAGES": "20",
        },
        "metadata": {"soil_journal": {
            "name": "journals/hysteresis-live",
            "mode": "records-readonly",
            "desktop": "fpl",
            "book": args.book,
            "renderer": "MuPresent 0.3.0",
            "refresh": "manual reread after 15s cache; no background polling",
        }},
    }
    kernel_path = spec / "kernel.json"
    if kernel_path.exists():
        backup = spec / f"kernel.json.bak-hysteresis-{stamp}"
        shutil.copy2(kernel_path, backup)
        receipt["backups"].append(str(backup))
    atomic_write(kernel_path, (json.dumps(kernel, indent=1) + "\n").encode(), 0o644)
    receipt["files"]["kernel.json"] = digest(kernel_path)
    receipt_path = args.receipt or (spec / "INSTALL-RECEIPT.json")
    atomic_write(receipt_path, (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode(), 0o644)
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
