# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contract and static-fallback tests for the typed mesh/field scene."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))

from mu_trajectory3d_present import MESH_SCHEMA, MuMesh3D, validate_scene
from mu_trajectory3d_static import mime_bundle, trajectory_svg

CACHE = ROOT / "artifacts" / "journals-transmog-enclosure-1212" / "scene-cache.json"


def scene(variant="enclosure-coupon"):
    cache = json.loads(CACHE.read_text(encoding="utf-8"))
    return next(item["scene"] for item in cache["variants"] if item["id"] == variant)


class Mesh3DContractTest(unittest.TestCase):
    def test_schema_is_bounded_and_validates_real_transmog_scene(self):
        value = scene()
        self.assertEqual(value["schema"], MESH_SCHEMA)
        validate_scene(value)
        self.assertEqual(value["mesh"]["triangle-count"], 1764)
        self.assertEqual(value["mesh"]["vertex-count"], 880)
        self.assertEqual(len(value["markers"]), 5)
        self.assertEqual(value["selected_marker"], "feature-2")
        bad = json.loads(json.dumps(value))
        bad["mesh"]["triangle-count"] = 0
        with self.assertRaises(ValueError):
            validate_scene(bad)

    def test_widget_accepts_mesh_scene_and_can_switch_variant(self):
        widget = MuMesh3D(scene=scene())
        self.assertEqual(widget.scene["mesh"]["triangle-count"], 1764)
        widget.select_marker("feature-3")
        self.assertEqual(widget.selected_marker, "feature-3")
        widget.replace_scene(scene())
        self.assertEqual(widget.scene["fields"][0]["method"], "ray-cast both directions to nearest exit")

    def test_static_fallback_is_script_free_and_uses_measured_field(self):
        value = scene()
        svg = trajectory_svg(value)
        self.assertIn('data-mu-schema="soil.mesh3d.scene.v1"', svg)
        self.assertIn("ray wall thickness", svg)
        self.assertIn("pocket", svg)
        self.assertNotIn("<script", svg.lower())
        self.assertNotIn("javascript:", svg.lower())
        self.assertLess(len(svg.encode()), 2_500_000)
        bundle = mime_bundle(value, include_png=False)
        self.assertIn("image/svg+xml", bundle)
        self.assertEqual(bundle["text/plain"], "3D mesh field: Transmog enclosure coupon · rich DFM\n")

    def test_esm_reuses_one_engine_and_has_mesh_pipeline(self):
        esm = (HERE.parent / "mu_trajectory3d.js").read_text(encoding="utf-8")
        for marker in ("MESH_SCHEMA", "MESH_WGSL", "triangle-list", "TRIANGLES", "mesh.vertices", "mesh3d.scene.v1", "selectedMarker", "selectMarker", "markers"):
            self.assertIn(marker, esm)
        self.assertNotIn("fetch(", esm)
        self.assertNotIn("eval(", esm)


if __name__ == "__main__":
    unittest.main()
