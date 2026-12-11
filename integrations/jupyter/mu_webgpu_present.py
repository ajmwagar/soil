#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Versioned Mu Present renderer backed by WebGPU.

The typed contract is unchanged: ``soil.mu.plot.v1``. This class only swaps the
presentation backend; Soil still owns the spec and all computation. Browser
capability negotiation, selection IDs, hover picking, zoom/pan, and the SVG
fallback live in ``mu_webgpu.js``.
"""
from __future__ import annotations

from pathlib import Path

import anywidget
import traitlets

MU_WEBGPU_RENDERER_VERSION = "0.2.0"
_ESM = Path(__file__).with_name("mu_webgpu.js").read_text(encoding="utf-8")


class MuWebGpuPresent(anywidget.AnyWidget):
    """Anywidget view for a typed Mu plot spec using WebGPU (SVG fallback)."""

    _esm = _ESM

    spec = traitlets.Dict(default_value={}).tag(sync=True)
    selected = traitlets.Dict(default_value={}).tag(sync=True)
    last_event = traitlets.Dict(default_value={}).tag(sync=True)
    status = traitlets.Unicode(default_value="").tag(sync=True)
    renderer = traitlets.Unicode(default_value="").tag(sync=True)

    def __init__(self, spec=None, **kwargs):
        super().__init__(spec=spec or {}, **kwargs)

    @property
    def renderer_version(self) -> str:
        return MU_WEBGPU_RENDERER_VERSION
