#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Typed WaveLab scalar-field animation presenter.

The widget ships ``soil.field.scalar.animation.v1`` data to the browser module
``mu_wavelab_animation.js``. The supported analytic variant carries compact wave
parameters; the browser evaluates the field in the fixed WGSL fragment shader.
The bounded sampled-array variant remains accepted for older scenes. No kernel
call is needed to replay a scene that is already loaded in the widget or in the
standalone replay HTML.

WebGPU is feature-detected in the browser. If ``navigator.gpu``, the adapter,
the context or the device is unavailable (including device loss), the same scene
is painted by the Canvas2D fallback and the actual mode is reported in
``renderer`` / ``fallback_reason``.
"""
from __future__ import annotations

import json
from pathlib import Path

import anywidget
import traitlets

MU_WAVELAB_RENDERER_VERSION = "0.3.0"
SCHEMA = "soil.field.scalar.animation.v1"
_ESM = Path(__file__).with_name("mu_wavelab_animation.js").read_text(encoding="utf-8")


def validate_scene(scene: dict) -> dict:
    """Validate the bounded portable contract without running a GPU."""
    if not isinstance(scene, dict):
        raise ValueError("scene must be an object")
    if scene.get("schema") != SCHEMA:
        raise ValueError(f"scene schema must be {SCHEMA}")
    grid = scene.get("grid") or {}
    nx, ny = int(grid.get("nx", 0)), int(grid.get("ny", 0))
    if not (1 <= nx <= 256 and 1 <= ny <= 256):
        raise ValueError("scene grid is outside 1..256")
    model = scene.get("model")
    if model:
        if model.get("kind") != "two-source-interference@1":
            raise ValueError("unsupported analytic model kind")
        if model.get("evaluation") != "wgsl-fragment":
            raise ValueError("analytic model must use the fixed wgsl-fragment evaluator")
        sources = model.get("sources")
        if not isinstance(sources, list) or not (1 <= len(sources) <= 8):
            raise ValueError("analytic source count is outside 1..8")
        for index, source in enumerate(sources):
            if not isinstance(source, dict):
                raise ValueError(f"source {index} is not an object")
            for key in ("x", "y", "amplitude", "phase"):
                if not isinstance(source.get(key), (int, float)):
                    raise ValueError(f"source {index} {key} is not numeric")
        if not (float(model.get("wavelength_m", 0)) > 0):
            raise ValueError("analytic wavelength must be positive")
        if not (float(model.get("regularization_m", 0)) > 0):
            raise ValueError("analytic regularization must be positive")
        return scene
    frames = scene.get("frames")
    if not isinstance(frames, list) or not (1 <= len(frames) <= 256):
        raise ValueError("scene frames must contain 1..256 frames")
    expected = nx * ny
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict):
            raise ValueError(f"frame {index} is not an object")
        if "values-base64" in frame:
            raw = str(frame["values-base64"])
            # base64 length must describe exactly nx*ny float32 values.
            if len(raw) % 4 or (len(raw) // 4) * 3 < expected * 4:
                raise ValueError(f"frame {index} base64 payload is not aligned")
        elif isinstance(frame.get("values"), list):
            if len(frame["values"]) != expected:
                raise ValueError(f"frame {index} has {len(frame['values'])} values, expected {expected}")
        else:
            raise ValueError(f"frame {index} has no typed values")
    return scene


class MuWaveLabAnimation(anywidget.AnyWidget):
    """Anywidget view for a typed animated scalar field."""

    _esm = _ESM

    scene = traitlets.Dict(default_value={}).tag(sync=True)
    status = traitlets.Unicode(default_value="").tag(sync=True)
    renderer = traitlets.Unicode(default_value="").tag(sync=True)
    fallback_reason = traitlets.Unicode(default_value="").tag(sync=True)
    last_event = traitlets.Dict(default_value={}).tag(sync=True)

    def __init__(self, scene=None, **kwargs):
        scene = scene or {}
        if scene:
            validate_scene(scene)
        super().__init__(scene=scene, **kwargs)

    @property
    def renderer_version(self) -> str:
        return MU_WAVELAB_RENDERER_VERSION

    @classmethod
    def from_json_path(cls, path: str | Path, **kwargs):
        return cls(scene=json.loads(Path(path).read_text(encoding="utf-8")), **kwargs)
