#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Mu gallery kernel for the Soil engineering image.

Only transport/version validation lives here. Cells are Soil source and are
evaluated by the external image runtime through `loam run soil-engineering`.
"""
from __future__ import annotations

from mu_gallery_kernel import MuGalleryKernel, execute_image, IMAGE_ID, ACTOR, SOCKET


class EngineeringGalleryKernel(MuGalleryKernel):
    implementation = "soil-engineering"
    implementation_version = "0.1.0"
    banner = "Soil engineering · native fpl:engineering provider"

    def _ensure_context(self):
        if self._tend_context_ready:
            return
        result = execute_image("(list (engineering/version) (engineering/provider))",
                               image_id=IMAGE_ID, actor=ACTOR, socket=SOCKET, timeout=30)
        if not result.ok:
            raise ValueError("engineering image context failed: " + (result.error or result.kind or "unavailable"))
        text = str(result.data)
        if "0.1.0" not in text or "fpl.engineering.native@0.1.0" not in text:
            raise ValueError("engineering image context is stale: " + text[:500])
        self._tend_context_ready = True
