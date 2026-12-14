#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Install the canonical SVG-first Mu gallery kernelspec.

This is a kernelspec-only installer. It never starts, stops, patches or resets a
Loam image and never edits a notebook. Existing kernelspec files are preserved
with timestamped backups and the deployment receipt records every digest.
"""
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
SOURCES = (
    "mu_present.py",
    "mu_static.py",
    "mu_gallery_kernel.py",
    "mu_gallery_launch.py",
    "loam_image_kernel.py",
    "loam_named_images.py",
    "canonical_kernel.py",
)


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
    parser.add_argument("--name", default="soil-mu-gallery")
    parser.add_argument("--display-name", default="Soil Mu gallery · canonical Present")
    parser.add_argument("--python", default="/home/ajmwagar/swiss-watch/jupyter-preview/venv/bin/python")
    parser.add_argument("--image-id", default="journals-mu")
    parser.add_argument("--image-actor", default="avery@fpl.dev")
    parser.add_argument("--socket", default="/home/ajmwagar/tmp/loam-mu-gallery-v2/loamd.sock")
    parser.add_argument("--loamd", default="/tmp/loamd-live")
    parser.add_argument("--library", type=Path, default=HERE.parents[1] / "lib/mu.soil")
    parser.add_argument("--runtime-library", type=Path, default=None, help="path visible to the image runtime; defaults to the installed copy")
    parser.add_argument("--receipt", type=Path, default=None)
    args = parser.parse_args()
    root = args.kernelspec_root.resolve()
    spec = root / args.name
    spec.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    receipt = {
        "schema": "soil.jupyter.mu-gallery-install.v1",
        "kernelspec": str(spec),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "backups": [],
        "files": {},
        "image_mutation": False,
        "renderer": "MuPresent 0.6.0 SVG-first with static fallback",
    }
    for name in SOURCES:
        source = HERE / name
        target = spec / name
        if target.exists():
            backup = spec / f"{name}.bak-first-cut-{stamp}"
            shutil.copy2(target, backup)
            receipt["backups"].append(str(backup))
        shutil.copy2(source, target)
        os.chmod(target, 0o644)
        receipt["files"][name] = digest(target)
    library = spec / "mu.soil"
    shutil.copy2(args.library.resolve(), library)
    os.chmod(library, 0o644)
    receipt["files"]["mu.soil"] = digest(library)
    runtime_library = (args.runtime_library or library).resolve()
    if not runtime_library.exists():
        raise SystemExit(f"runtime library does not exist: {runtime_library}")
    receipt["runtime_library"] = str(runtime_library)
    receipt["runtime_library_sha256"] = digest(runtime_library)
    kernel = {
        "argv": [args.python, "{resource_dir}/mu_gallery_launch.py", "-f", "{connection_file}"],
        "display_name": args.display_name,
        "language": "soil",
        "env": {
            "MU_IMAGE_ID": args.image_id,
            "MU_IMAGE_SOCKET": args.socket,
            "LOAMD_BIN": args.loamd,
            "MU_IMAGE_ACTOR": args.image_actor,
            "MU_LIBRARY": str(runtime_library),
        },
        "metadata": {
            "soil_journal": {
                "name": "journals/mu-gallery",
                "renderer": "MuPresent 0.6.0",
                "mode": "mu-gallery",
                "library": "lib/mu.soil",
                "first_paint": "svg",
                "webgpu": "not-promoted",
            }
        },
    }
    kernel_path = spec / "kernel.json"
    if kernel_path.exists():
        backup = spec / f"kernel.json.bak-first-cut-{stamp}"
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
