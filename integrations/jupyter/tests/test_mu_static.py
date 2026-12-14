# SPDX-License-Identifier: MIT OR Apache-2.0
"""Cold-reopen fallback tests for typed Mu specs."""
import base64
import json
import shutil
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))

import mu_static


LINE = {
    "schema": "soil.mu.plot.v1", "kind": "line", "title": "line <safe>",
    "x-label": "x", "y-label": "y",
    "series": [{"name": "signal", "points": [[0, 1], [1, 2], [2, 0]]}],
}
HEAT = {
    "schema": "soil.mu.plot.v1", "kind": "heatmap", "title": "field",
    "field": {"nx": 2, "ny": 2, "x0": -1, "x1": 1, "y0": -1, "y1": 1,
              "values": [0, 1, 2, 3], "unit": "amplitude"},
}


class MuStaticTest(unittest.TestCase):
    def test_line_fallback_has_standard_mimes_and_escapes_title(self):
        data = mu_static.mime_bundle(LINE, include_png=False)
        self.assertIn("<svg", data["image/svg+xml"])
        self.assertIn("signal", data["text/plain"])
        self.assertIn("&lt;safe&gt;", data["image/svg+xml"])
        self.assertNotIn("<script", data["image/svg+xml"].lower())
        self.assertNotIn("javascript:", data["image/svg+xml"].lower())

    def test_heatmap_paints_bounded_cells_and_colorbar(self):
        svg = mu_static.plot_svg(HEAT)
        self.assertEqual(svg.count("<rect"), 2 * 2 + 24 + 2)  # cells + colorbar + background/frame
        self.assertIn("mu-field", svg)
        self.assertIn("amplitude", svg)

    @unittest.skipUnless(shutil.which("rsvg-convert"), "rsvg-convert unavailable")
    def test_png_is_optional_but_real_when_tool_exists(self):
        data = mu_static.mime_bundle(LINE)
        self.assertIn("image/png", data)
        raw = base64.b64decode(data["image/png"])
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertLess(len(raw), 3_500_001)

    def test_widget_state_round_trip_has_canonical_spec(self):
        try:
            record = mu_static.widget_state(LINE, "abc123")
        except ImportError:
            self.skipTest("anywidget is not installed")
        self.assertEqual(record["model_module"], "anywidget")
        self.assertEqual(record["state"]["spec"]["title"], LINE["title"])
        self.assertTrue(record["state"]["_esm"])
        self.assertTrue(record["state"]["_css"])

    def test_attach_saved_widget_state_skips_untyped_outputs(self):
        doc = {"metadata": {}, "cells": [{"cell_type": "code", "outputs": [
            {"data": {"application/vnd.mu.present.v1+json": LINE,
                      "application/vnd.jupyter.widget-view+json": {"model_id": "m1"}}},
            {"data": {"text/plain": "not a Mu view"}},
        ]}]}
        try:
            added = mu_static.attach_saved_widget_state(doc)
        except ImportError:
            self.skipTest("anywidget is not installed")
        self.assertGreaterEqual(added, 1)
        state = doc["metadata"]["widgets"]["application/vnd.jupyter.widget-state+json"]["state"]
        self.assertIn("m1", state)
        self.assertTrue(any(item.get("model_name") == "LayoutModel" for item in state.values()))
        self.assertLessEqual(len(json.dumps(doc)), 4_000_000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
