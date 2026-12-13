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
import math
import struct
from pathlib import Path

import anywidget
import traitlets

MU_TRAJECTORY3D_RENDERER_VERSION = "0.2.0"
SCHEMA = "soil.trajectory3d.scene.v1"
MESH_SCHEMA = "soil.mesh3d.scene.v1"
MAX_TRAILS = 8
MAX_POINTS = 4096
_ESM = Path(__file__).with_name("mu_trajectory3d.js").read_text(encoding="utf-8")


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} is not numeric")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} is not finite")
    return number


def _validate_range(label, minimum, maximum):
    lo, hi = _number(minimum, f"{label} minimum"), _number(maximum, f"{label} maximum")
    if hi < lo:
        raise ValueError(f"{label} maximum is below its minimum")
    return lo, hi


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


def _decode_f32(text, expected, name):
    try:
        raw = base64.b64decode(str(text), validate=True)
    except Exception as error:  # noqa: BLE001
        raise ValueError(f"{name} is not valid base64") from error
    if len(raw) != expected * 4:
        raise ValueError(f"{name} has {len(raw)} bytes, expected {expected * 4}")
    values = struct.unpack("<%df" % expected, raw)
    if any(value != value or abs(value) == float("inf") for value in values):
        raise ValueError(f"{name} contains a non-finite value")
    return values


def _decode_u32(text, expected, name):
    try:
        raw = base64.b64decode(str(text), validate=True)
    except Exception as error:  # noqa: BLE001
        raise ValueError(f"{name} is not valid base64") from error
    if len(raw) != expected * 4:
        raise ValueError(f"{name} has {len(raw)} bytes, expected {expected * 4}")
    return struct.unpack("<%dI" % expected, raw)


def validate_scene(scene: dict) -> dict:
    """Validate the bounded portable contract without running a renderer."""
    if not isinstance(scene, dict):
        raise ValueError("scene must be an object")
    if scene.get("schema") == MESH_SCHEMA:
        mesh = scene.get("mesh")
        if not isinstance(mesh, dict):
            raise ValueError("mesh scene requires a mesh object")
        vc, tc = mesh.get("vertex-count"), mesh.get("triangle-count")
        if not isinstance(vc, int) or not (3 <= vc <= 250000):
            raise ValueError("mesh vertex-count is outside 3..250000")
        if not isinstance(tc, int) or not (1 <= tc <= 500000):
            raise ValueError("mesh triangle-count is outside 1..500000")
        _decode_positions(mesh.get("positions-base64"), vc, "mesh positions")
        indices = _decode_u32(mesh.get("indices-base64"), tc * 3, "mesh indices")
        if any(index >= vc for index in indices):
            raise ValueError("mesh index is outside the vertex buffer")
        bounds = scene.get("bounds")
        if bounds is not None:
            if not isinstance(bounds, dict):
                raise ValueError("mesh bounds must be an object")
            for axis in ("x", "y", "z"):
                pair = bounds.get(axis)
                if pair is None:
                    continue
                if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                    raise ValueError(f"bounds.{axis} must be a two-number range")
                _validate_range(f"bounds.{axis}", pair[0], pair[1])
        fields = scene.get("fields")
        if fields is not None:
            if not isinstance(fields, list) or len(fields) > 8:
                raise ValueError("fields must be an array of at most 8 entries")
            for index, field in enumerate(fields):
                if not isinstance(field, dict):
                    raise ValueError(f"field {index} is not an object")
                values = _decode_f32(field.get("values-base64"), vc, f"field {index}")
                if not values:
                    raise ValueError(f"field {index} is empty")
                if "min" in field or "max" in field:
                    lo = _number(field.get("min"), f"field {index}.min")
                    hi = _number(field.get("max"), f"field {index}.max")
                    if hi < lo:
                        raise ValueError(f"field {index} maximum is below its minimum")
                    actual_lo, actual_hi = min(values), max(values)
                    tolerance = max(1e-6, abs(hi - lo) * 1e-6)
                    if actual_lo < lo - tolerance or actual_hi > hi + tolerance:
                        raise ValueError(f"field {index} values fall outside its declared range")
        markers = scene.get("markers")
        if markers is not None:
            if not isinstance(markers, list) or len(markers) > 64:
                raise ValueError("markers must be an array of at most 64 entries")
            ids = set()
            for index, marker in enumerate(markers):
                if not isinstance(marker, dict):
                    raise ValueError(f"marker {index} is not an object")
                marker_id = str(marker.get("id") or "")
                if not marker_id or marker_id in ids:
                    raise ValueError(f"marker {index} has a missing or duplicate id")
                ids.add(marker_id)
                position = marker.get("position")
                if not isinstance(position, (list, tuple)) or len(position) < 3:
                    raise ValueError(f"marker {index} has no 3D position")
                for axis, value in zip(("x", "y", "z"), position[:3]):
                    _number(value, f"marker {index}.{axis}")
            selected = scene.get("selected_marker")
            if selected not in (None, "") and str(selected) not in ids:
                raise ValueError("selected_marker does not name a marker")
        return scene
    if scene.get("schema") != SCHEMA:
        raise ValueError(f"scene schema must be {SCHEMA} or {MESH_SCHEMA}")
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
    """Anywidget view for a typed 3D trajectory or mesh-field scene."""

    _esm = _ESM

    scene = traitlets.Dict(default_value={}).tag(sync=True)
    status = traitlets.Unicode(default_value="").tag(sync=True)
    renderer = traitlets.Unicode(default_value="").tag(sync=True)
    fallback_reason = traitlets.Unicode(default_value="").tag(sync=True)
    selected_marker = traitlets.Unicode(default_value="").tag(sync=True)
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

    def select_marker(self, marker_id: str | None) -> None:
        self.selected_marker = "" if marker_id is None else str(marker_id)


class MuMesh3D(MuTrajectory3D):
    """Typed mesh/field scene using the same bounded 3D renderer engine."""

    @classmethod
    def from_json_path(cls, path: str | Path, **kwargs):
        scene = json.loads(Path(path).read_text(encoding="utf-8"))
        if scene.get("schema") != MESH_SCHEMA:
            raise ValueError(f"expected a {MESH_SCHEMA} scene")
        return cls(scene=scene, **kwargs)
