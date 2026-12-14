# SPDX-License-Identifier: MIT OR Apache-2.0
"""Tests for embedding a typed GPU scene in a saved animation poster."""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "journals"))

import persist_gpu_scene as persist

SCENE = {
    "schema": persist.SCHEMA,
    "grid": {"nx": 128, "ny": 128, "x0": -0.15, "x1": 0.15, "y0": -0.15, "y1": 0.15},
    "model": {
        "kind": "two-source-interference@1",
        "evaluation": "wgsl-fragment",
        "sources": [
            {"x": -0.04, "y": 0, "amplitude": 0.012, "phase": 0},
            {"x": 0.04, "y": 0, "amplitude": 0.012, "phase": 0},
        ],
        "wavelength_m": 0.02,
        "regularization_m": 0.005,
    },
}


class PersistGpuSceneTest(unittest.TestCase):
    def test_attaches_typed_scene_to_saved_poster(self):
        doc = {"metadata": {}, "cells": [{"cell_type": "code", "outputs": [
            {"data": {"image/png": "abc", "text/plain": "poster"}},
        ]}]}
        self.assertEqual(persist.attach(doc, SCENE, "vfs://fpl/scene.json"), 1)
        data = doc["cells"][0]["outputs"][0]["data"]
        self.assertEqual(data[persist.MIME]["schema"], persist.SCHEMA)
        meta = doc["cells"][0]["outputs"][0]["metadata"]["mu"]
        self.assertEqual(meta["schema"], persist.SCHEMA)
        self.assertEqual(doc["metadata"]["soil_journal"]["scene_schema"], persist.SCHEMA)

    def test_rejects_non_analytic_or_unbounded_scene(self):
        bad = json.loads(json.dumps(SCENE))
        bad["model"]["sources"] = []
        with self.assertRaises(ValueError):
            persist.validate_scene(bad)
        bad = json.loads(json.dumps(SCENE))
        bad["model"]["sources"] = [{"x": 0, "y": 0, "amplitude": 0, "phase": 0}] * 9
        with self.assertRaises(ValueError):
            persist.validate_scene(bad)

    def test_requires_a_saved_poster(self):
        with self.assertRaises(ValueError):
            persist.attach({"metadata": {}, "cells": []}, SCENE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
