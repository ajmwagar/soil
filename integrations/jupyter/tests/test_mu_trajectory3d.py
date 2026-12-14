# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contract tests for the typed 3D trajectory scene and static fallback."""
from __future__ import annotations

import base64
import json
import struct
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

try:
    from mu_trajectory3d_present import (
        MU_TRAJECTORY3D_RENDERER_VERSION, SCHEMA, MuTrajectory3D, validate_scene,
    )
except ImportError as exc:  # pragma: no cover
    MuTrajectory3D = None
    IMPORT_ERROR = exc

from mu_trajectory3d_static import mime_bundle, trajectory_svg

FIXTURES = HERE.parent / "fixtures"


def fixture(name="lorenz_trajectory_scene.json"):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def small_scene(points=4):
    def trail(name, colour, offset):
        values = []
        for i in range(points):
            values.extend((float(i), float(i * offset), float(i % 2)))
        return {"id": name, "label": name, "color": colour, "point-count": points,
                "positions-base64": base64.b64encode(struct.pack("<%df" % len(values), *values)).decode()}
    return {
        "schema": SCHEMA, "provider": "soil:numerics@test", "title": "test trails",
        "units": {"x": "x", "y": "y", "z": "z", "t": "t"},
        "time": {"start": 0, "duration": 3, "dt": 1, "fps": 10},
        "parameters": {"rho": 28}, "parameters-schema": [
            {"name": "rho", "label": "ρ", "type": "range", "min": 10, "max": 40, "step": 1, "value": 28}
        ],
        "provenance": {"model": "lorenz-63", "source": "lib/numerics.soil"},
        "trails": [trail("reference", "#2f6fed", 1), trail("perturbed", "#d97706", 1.1)],
        "probe": {"indices": [0, points - 1], "reference": [[0, 0, 0], [points - 1, points - 1, (points - 1) % 2]],
                  "perturbed": [[0, 0, 0], [points - 1, (points - 1) * 1.1, (points - 1) % 2]]},
    }


@unittest.skipIf(MuTrajectory3D is None, "anywidget/traitlets not installed")
class TrajectoryContractTest(unittest.TestCase):
    def test_schema_is_versioned_and_bounded(self):
        self.assertEqual(SCHEMA, "soil.trajectory3d.scene.v1")
        validate_scene(small_scene())
        bad = small_scene()
        bad["trails"][0]["point-count"] = 1
        with self.assertRaises(ValueError):
            validate_scene(bad)
        bad = small_scene()
        bad["trails"][0]["positions-base64"] = "AAAA"
        with self.assertRaises(ValueError):
            validate_scene(bad)

    def test_widget_preserves_typed_scene(self):
        if MuTrajectory3D is None:
            self.skipTest(f"anywidget/traitlets unavailable: {IMPORT_ERROR}")
        widget = MuTrajectory3D(scene=small_scene())
        self.assertEqual(widget.renderer_version, MU_TRAJECTORY3D_RENDERER_VERSION)
        self.assertEqual(widget.scene["schema"], SCHEMA)
        self.assertEqual(widget.last_event, {})

    def test_static_fallback_is_script_free_and_deterministic(self):
        scene = small_scene()
        first = trajectory_svg(scene)
        second = trajectory_svg(scene)
        self.assertEqual(first, second)
        self.assertIn('data-mu-schema="soil.trajectory3d.scene.v1"', first)
        self.assertIn("reference", first)
        self.assertIn("perturbed", first)
        self.assertIn("separation |Δ(t)|", first)
        self.assertIn("z(t) · both trails", first)
        self.assertNotIn("<script", first.lower())
        self.assertNotIn("javascript:", first.lower())
        bundle = mime_bundle(scene, include_png=False)
        self.assertIn("image/svg+xml", bundle)
        self.assertIn("text/plain", bundle)

    def test_real_generated_scene_passes_contract_and_probe(self):
        scene = fixture()
        validate_scene(scene)
        self.assertEqual(scene["parameters"]["rho"], 28.0)
        self.assertEqual([t["point-count"] for t in scene["trails"]], [601, 601])
        self.assertGreater(scene["probe"]["final_separation"], 1.0)
        sim = fixture("lorenz_trajectory_scene_rho35.json")
        self.assertEqual(sim["parameters"]["rho"], 35.0)
        self.assertGreater(sim["probe"]["final_separation"], scene["probe"]["final_separation"])
        svg = trajectory_svg(scene)
        self.assertLess(len(svg.encode()), 2_500_000)

    def test_esm_has_real_gpu_fallbacks_bounded_buffers_and_no_execution(self):
        esm = (HERE.parent / "mu_trajectory3d.js").read_text(encoding="utf-8")
        for marker in (
            "navigator.gpu", "requestAdapter", "requestDevice", "createShaderModule",
            "device.lost", "webgl2", "Canvas2D fallback", "MAX_FRAMEBUFFER_DIM",
            "MAX_DPR", "positions-base64", "readPixels", "setTime", "pickAt",
            "validateProbe", "soil.trajectory3d.scene.v1", "orbit", "zoom",
            "LINE_WGSL", "replaceScene", "pointPipeline", "pointPositions",
            "trailRange", "trail-length", "drawPlots", "separationSeries",
            "mt-time-chart", "mt-sep-chart",
        ):
            self.assertIn(marker, esm)
        self.assertIn("const LINE_WGSL", esm)
        self.assertIn("topology:'point-list'", esm)
        self.assertIn("drawPlots", esm)
        self.assertNotIn("scene.wgsl", esm)
        self.assertNotIn("scene.shader", esm)
        self.assertNotIn("eval(", esm)
        self.assertNotIn("fetch(", esm)


if __name__ == "__main__":
    unittest.main()
