# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contract tests for the bounded WaveLab WebGPU animation (no GPU required)."""
from __future__ import annotations

import base64
import json
import struct
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))

try:
    from mu_wavelab_animation_present import (
        MU_WAVELAB_RENDERER_VERSION,
        SCHEMA,
        MuWaveLabAnimation,
        validate_scene,
    )
except ImportError as exc:  # pragma: no cover - optional integration deps
    MuWaveLabAnimation = None
    IMPORT_ERROR = exc


def make_scene(nx=5, ny=4, frames=3):
    return {
        "schema": SCHEMA,
        "provider": "soil:waves@test",
        "title": "test field",
        "units": {"x": "m", "y": "m", "z": "amplitude", "t": "s"},
        "grid": {"nx": nx, "ny": ny, "x0": -1, "x1": 1, "y0": -2, "y1": 2},
        "playback": {"fps": 12, "loop": True},
        "field": {"schema": "soil.field.scalar.v1"},
        "frames": [
            {
                "index": i,
                "t": i / 12,
                "values": [float(i + j) for j in range(nx * ny)],
            }
            for i in range(frames)
        ],
    }


@unittest.skipIf(MuWaveLabAnimation is None, "anywidget/traitlets not installed")
class WaveLabContractTest(unittest.TestCase):
    def test_schema_is_versioned_and_bounded(self):
        self.assertEqual(SCHEMA, "soil.field.scalar.animation.v1")
        scene = validate_scene(make_scene())
        self.assertEqual(scene["schema"], SCHEMA)
        bad = make_scene(nx=257)
        with self.assertRaises(ValueError):
            validate_scene(bad)
        too_many = make_scene(frames=257)
        with self.assertRaises(ValueError):
            validate_scene(too_many)

    def test_float32_base64_payload_is_accepted(self):
        scene = make_scene()
        for frame in scene["frames"]:
            values = frame.pop("values")
            frame["values-base64"] = base64.b64encode(struct.pack("<%df" % len(values), *values)).decode()
        validate_scene(scene)

    def test_python_widget_preserves_typed_scene(self):
        if MuWaveLabAnimation is None:
            self.skipTest(f"anywidget/traitlets unavailable: {IMPORT_ERROR}")
        scene = make_scene()
        widget = MuWaveLabAnimation(scene=scene)
        self.assertEqual(widget.renderer_version, MU_WAVELAB_RENDERER_VERSION)
        self.assertEqual(widget.scene["schema"], SCHEMA)
        self.assertEqual(widget.scene["grid"]["nx"], 5)
        self.assertEqual(widget.last_event, {})

    def test_esm_has_real_gpu_fallback_loss_and_bounded_framebuffer(self):
        esm = (HERE.parent / "mu_wavelab_animation.js").read_text(encoding="utf-8")
        for marker in (
            "navigator.gpu", "requestAdapter", "requestDevice", "createShaderModule",
            "device.lost", "Canvas2D fallback", "dataColor", "MAX_FRAMEBUFFER_DIM",
            "MAX_DPR", "readPixels", "setTime", "pickAt", "testHooks",
            "soil.field.scalar.animation.v1", "values-base64", "ANALYTIC_WGSL",
            "wgsl-fragment", "validateProbe", "readbackQualification", "isFallbackAdapter",
            "softwareAdapter", "plotFramebuffer", "two-source-interference@1",
            "render({ model, el })", "_wlModel", "change:scene", "change:status",
            "equalUnitsPerPixel", "pixelsPerUnit", "detectTheme", "data-theme", "plotCss",
        ):
            self.assertIn(marker, esm)
        self.assertIn("const FIELD_WGSL", esm)
        self.assertIn("const ANALYTIC_WGSL", esm)
        self.assertNotIn("scene.wgsl", esm)
        self.assertNotIn("scene.shader", esm)
        self.assertNotIn("eval(", esm)
        self.assertNotIn("fetch(", esm)

    def test_analytic_scene_requires_compact_bounded_parameters(self):
        scene = {
            "schema": SCHEMA,
            "provider": "soil:waves@test",
            "units": {"x": "m", "y": "m", "z": "amplitude", "t": "s"},
            "grid": {"nx": 128, "ny": 128, "x0": -1, "x1": 1, "y0": -1, "y1": 1},
            "playback": {"fps": 60, "loop": True, "duration_s": 2},
            "model": {
                "kind": "two-source-interference@1",
                "evaluation": "wgsl-fragment",
                "sources": [
                    {"x": -0.04, "y": 0, "amplitude": 0.012, "phase": 0},
                    {"x": 0.04, "y": 0, "amplitude": 0.012, "phase": 0},
                ],
                "wavelength_m": 0.02,
                "speed_m_s": 0.1,
                "regularization_m": 0.005,
                "time": {"start_s": 0, "duration_s": 2},
                "display": {"z-min": -0.55, "z-max": 0.55},
            },
        }
        validate_scene(scene)
        scene["model"]["sources"] = []
        with self.assertRaises(ValueError):
            validate_scene(scene)

    def test_generated_scene_if_present_matches_contract(self):
        candidates = [
            ROOT / "artifacts" / "journals-mu-webgpu-animation-gpu-1212" / "wavelab_scene.json",
            ROOT / "artifacts" / "wavelab-animation-1212" / "wavelab_gpu_scene.json",
            ROOT / "artifacts" / "wavelab-animation-1212" / "wavelab_scene.json",
        ]
        path = next((p for p in candidates if p.exists()), None)
        if path is None:
            self.skipTest("generated scene not present in this checkout")
        scene = json.loads(path.read_text(encoding="utf-8"))
        validate_scene(scene)
        self.assertEqual(scene["schema"], SCHEMA)
        if scene.get("model"):
            self.assertEqual(scene["model"]["evaluation"], "wgsl-fragment")
            self.assertLessEqual(len(scene["model"]["sources"]), 8)
            self.assertNotIn("frames", scene)
        else:
            self.assertGreaterEqual(len(scene["frames"]), 1)
            self.assertIn("z-min", scene)
            self.assertIn("z-max", scene)


if __name__ == "__main__":
    unittest.main()
