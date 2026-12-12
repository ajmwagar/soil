#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Typed 3D trajectory presenter for ``soil.trajectory3d.scene.v1``.

The widget ships compact float32 trajectory buffers and typed parameter/provenance
metadata to ``mu_trajectory3d.js``. Soil owns the simulation; the browser only
draws the scene. WebGPU is feature-detected, with WebGL2 and Canvas2D fallbacks
reported honestly. A saved static SVG/PNG fallback is produced separately by
``mu_trajectory3d_static`` and attached by the notebook/static publish path.
"""
from __future__ import annotations

import base64
import json
import struct
from pathlib import Path

import anywidget
import traitlets

MU_TRAJECTORY3D_RENDERER_VERSION = "0.1.0"
SCHEMA = "soil.trajectory3d.scene.v1"
MAX_TRAILS = 8
MAX_POINTS = 4096
_ESM = Path(__file__).with_name("mu_trajectory3d.js").read_text(encoding="utf-8")


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} is not numeric")
    return float(value)


def _decode_positions(text, expected, name):
    try:
        raw = base64.b64decode(str(text), validate=True)
    except Exception as error:  # noqa: BLE001 - transport payload is untrusted
        raise ValueError(f"{name} is not valid base64") from error
    if len(raw) != expected * 12:
        raise ValueError(f"{name} has {len(raw)} bytes, expected {expected * 12}")
    values = struct.unpack("<%df" % (expected * 3), raw)
    if any(value != value or abs(value) == float("inf") for value in values):
        raise ValueError(f"{name} contains a non-finite value")
    return values


def validate_scene(scene: dict) -> dict:
    """Validate the bounded portable contract without running a renderer."""
    if not isinstance(scene, dict):
        raise ValueError("scene must be an object")
    if scene.get("schema") != SCHEMA:
        raise ValueError(f"scene schema must be {SCHEMA}")
    trails = scene.get("trails")
    if not isinstance(trails, list) or not (1 <= len(trails) <= MAX_TRAILS):
        raise ValueError(f"scene trails must contain 1..{MAX_TRAILS} entries")
    for index, trail in enumerate(trails):
        if not isinstance(trail, dict):
            raise ValueError(f"trail {index} is not an object")
        count = trail.get("point-count")
        if not isinstance(count, int) or not (2 <= count <= MAX_POINTS):
            raise ValueError(f"trail {index} point-count is outside 2..{MAX_POINTS}")
        if "positions-base64" not in trail and not isinstance(trail.get("points"), list):
            raise ValueError(f"trail {index} has no typed positions")
        if "positions-base64" in trail:
            _decode_positions(trail["positions-base64"], count, f"trail {index} positions")
        time = scene.get("time") or {}
        _number(time.get("duration", 0), "time.duration")
        if float(time.get("duration", 0)) <= 0:
            raise ValueError("scene time.duration must be positive")
    params = scene.get("parameters")
    if params is not None and not isinstance(params, dict):
        raise ValueError("scene parameters must be an object")
    schema = scene.get("parameters-schema")
    if schema is not None and not isinstance(schema, list):
        raise ValueError("scene parameters-schema must be an array")
    provenance = scene.get("provenance")
    if provenance is not None and not isinstance(provenance, dict):
        raise ValueError("scene provenance must be an object")
    return scene


class MuTrajectory3D(anywidget.AnyWidget):
    """Anywidget view for a typed 3D trajectory scene."""

    _esm = _ESM

    scene = traitlets.Dict(default_value={}).tag(sync=True)
    status = traitlets.Unicode(default_value="").tag(sync=True)
    renderer = traitlets.Unicode(default_value="").tag(sync=True)
    fallback_reason = traitlets.Unicode(default_value="").tag(sync=True)
    last_event = traitlets.Dict(default_value={}).tag(sync=True)
    pending_parameters = traitlets.Dict(default_value={}).tag(sync=True)

    def __init__(self, scene=None, **kwargs):
        scene = scene or {}
        if scene:
            validate_scene(scene)
        super().__init__(scene=scene, **kwargs)

    @property
    def renderer_version(self) -> str:
        return MU_TRAJECTORY3D_RENDERER_VERSION

    @classmethod
    def from_json_path(cls, path: str | Path, **kwargs):
        return cls(scene=json.loads(Path(path).read_text(encoding="utf-8")), **kwargs)

    def replace_scene(self, scene: dict) -> None:
        validate_scene(scene)
        self.scene = scene
