#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Attach the compact typed GPU scene to an executed WaveLab animation notebook.

The poster/link cell already survives a cold reopen. This adds the canonical
``soil.field.scalar.animation.v1`` scene itself to the saved poster output as a
non-rendered MIME plus metadata, so the typed scene can be recovered without the
kernel or the VFS. It does not evaluate Soil or replace the WebGPU/Canvas2D
renderer.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

SCHEMA = "soil.field.scalar.animation.v1"
MIME = "application/vnd.mu.scene.v1+json"
MAX_SCENE_BYTES = 256_000


def validate_scene(scene: dict) -> None:
    if not isinstance(scene, dict) or scene.get("schema") != SCHEMA:
        raise ValueError("scene is not soil.field.scalar.animation.v1")
    if len(json.dumps(scene, separators=(",", ":")).encode("utf-8")) > MAX_SCENE_BYTES:
        raise ValueError("scene exceeds the bounded notebook payload")
    grid = scene.get("grid") or {}
    if not (1 <= int(grid.get("nx", 0)) <= 256 and 1 <= int(grid.get("ny", 0)) <= 256):
        raise ValueError("scene grid is outside 1..256")
    model = scene.get("model")
    if model is not None:
        if model.get("kind") != "two-source-interference@1":
            raise ValueError("unsupported analytic model kind")
        if model.get("evaluation") != "wgsl-fragment":
            raise ValueError("analytic scene must use the fixed wgsl-fragment evaluator")
        sources = model.get("sources")
        if not isinstance(sources, list) or not (1 <= len(sources) <= 8):
            raise ValueError("analytic source count is outside 1..8")


def attach(document: dict, scene: dict, vfs_path: str | None = None) -> int:
    validate_scene(scene)
    scene_json = json.dumps(scene, separators=(",", ":"))
    scene_sha = hashlib.sha256(scene_json.encode("utf-8")).hexdigest()
    attached = 0
    for cell in document.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        for output in cell.get("outputs", []):
            data = output.get("data") if isinstance(output, dict) else None
            if not isinstance(data, dict) or "image/png" not in data:
                continue
            data[MIME] = scene
            metadata = output.setdefault("metadata", {})
            mu = metadata.setdefault("mu", {})
            mu.update({
                "renderer": "MuWaveLabAnimation",
                "version": "0.2.0",
                "schema": SCHEMA,
                "scene_sha256": scene_sha,
                "persistence": "typed scene embedded in saved output; VFS/replay remains authoritative",
            })
            if vfs_path:
                mu["scene_vfs"] = vfs_path
            attached += 1
            break
        if attached:
            break
    if not attached:
        raise ValueError("no saved PNG poster output found")
    journal = document.setdefault("metadata", {}).setdefault("soil_journal", {})
    journal["scene_schema"] = SCHEMA
    journal["scene_sha256"] = scene_sha
    journal["scene_persistence"] = "typed scene embedded in the saved poster output; no per-frame arrays"
    if vfs_path:
        journal["scene_vfs"] = vfs_path
    return attached


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("notebook", type=Path)
    parser.add_argument("--scene", type=Path, required=True)
    parser.add_argument("--vfs-path", default=None)
    args = parser.parse_args()
    document = json.loads(args.notebook.read_text())
    scene = json.loads(args.scene.read_text())
    count = attach(document, scene, args.vfs_path)
    fd, temporary = tempfile.mkstemp(prefix=args.notebook.name + ".", dir=str(args.notebook.parent))
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(document, indent=1, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, args.notebook)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    print(json.dumps({"ok": True, "notebook": str(args.notebook), "attached": count, "scene_sha256": hashlib.sha256(json.dumps(scene, separators=(",", ":")).encode()).hexdigest()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
