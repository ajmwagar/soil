# SPDX-License-Identifier: MIT OR Apache-2.0
"""Tests for the bounded warm-browser/Loam recompute bridge and last-good fallback."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
from mu_trajectory3d_bridge import TrajectoryComputeBridge, _decode_soil_result, lorenz_trails_expression


class TrajectoryBridgeTest(unittest.TestCase):
    def test_expression_is_bounded_and_uses_existing_numerics_library(self):
        expression = lorenz_trails_expression(rho=35, steps=20, dt=0.05)
        self.assertIn("numerics/lorenz-trails", expression)
        self.assertIn(":rho 35.0", expression)
        self.assertIn("20", expression)
        self.assertNotIn("python", expression.lower())

    def test_decodes_quoted_and_bare_json(self):
        payload = {"schema": "soil.trajectory3d.scene.v1", "ok": True}
        text = json.dumps(payload)
        self.assertEqual(_decode_soil_result(text), payload)
        self.assertEqual(_decode_soil_result(json.dumps(text)), payload)
        with self.assertRaises(ValueError):
            _decode_soil_result("no json here")

    def test_failed_recompute_returns_explicit_last_good_scene(self):
        fixture = json.loads((HERE.parent / "fixtures" / "lorenz_trajectory_scene.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            last_good = Path(tmp) / "last-good.json"
            last_good.write_text(json.dumps(fixture), encoding="utf-8")
            bridge = TrajectoryComputeBridge(backend="browser", last_good_path=last_good)
            with mock.patch.object(bridge, "_browser", side_effect=RuntimeError("warm runtime unavailable")):
                result = bridge.compute({"rho": 35})
            self.assertFalse(result.ok)
            self.assertEqual(result.status, "stale-last-good")
            self.assertIn("warm runtime unavailable", result.error)
            self.assertEqual(result.scene["provenance"]["generation"]["bridge"]["status"], "stale-last-good")
            self.assertEqual(result.scene["schema"], "soil.trajectory3d.scene.v1")

    def test_cancel_before_compute_does_not_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            last_good = Path(tmp) / "last-good.json"
            bridge = TrajectoryComputeBridge(backend="browser", last_good_path=last_good)
            event = threading.Event(); event.set()
            result = bridge.compute({"rho": 35}, cancel_event=event)
            self.assertFalse(result.ok)
            self.assertIn("cancelled", result.error)
            self.assertFalse(last_good.exists())

    def test_warm_browser_recompute_is_actual_soil_wasm(self):
        try:
            import playwright  # noqa: F401
        except ImportError:
            self.skipTest("playwright not installed")
        from soil_browser_eval import evaluate_expression

        receipt = evaluate_expression("(+ 40 2)", timeout=60)
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["result"].strip(), "42")
        self.assertEqual(receipt["wasm"]["sha256"], "42ac825be75973330fb6f6f17900ae1cfb0f93aecc5a049e53b94e98755cbf7f")
        self.assertEqual(receipt["engine"], "chromium")


if __name__ == "__main__":
    unittest.main()
