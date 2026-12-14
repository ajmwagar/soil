# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contract tests for the canonical SVG-first Mu Present renderer."""
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))

try:
    from mu_present import MU_RENDERER_VERSION, MuPresent
except ImportError as exc:  # pragma: no cover - optional integration deps
    MuPresent = None
    IMPORT_ERROR = exc


@unittest.skipIf(MuPresent is None, "anywidget/traitlets not installed")
class MuPresentTest(unittest.TestCase):
    @unittest.skipIf(MuPresent is None, "anywidget/traitlets not installed")
    def test_version_and_typed_contract(self):
        self.assertEqual(MU_RENDERER_VERSION, "0.6.0")
        widget = MuPresent(spec={"schema": "soil.mu.plot.v1", "kind": "line", "series": []})
        self.assertEqual(widget.spec["schema"], "soil.mu.plot.v1")
        self.assertEqual(widget.renderer_version, "0.6.0")

    def test_esm_is_svg_first_with_quiet_menu(self):
        esm = MuPresent._esm
        for marker in ("const W = 720", "stroke-dasharray=\"2 5\"", "mu-menu-btn", "Show table", "Download CSV", "Export SVG", "Export PNG", "Show source", "Auto-scale Y", "Enable XY zoom (scatter)", "mu-legend", "mu-controls", "parameter", "syncControls", "normalizeField", "fieldColor", "mu-field"):
            self.assertIn(marker, esm)
        self.assertIn("color-scheme:light dark", MuPresent._css)
        self.assertIn("var(--jp-layout-color0", MuPresent._css)
        self.assertIn(".mu-status.mu-stale", MuPresent._css)
        self.assertIn("statusEl.classList.toggle('mu-stale'", esm)
        self.assertIn("var(--jp-ui-font-color0", MuPresent._css)
        self.assertNotIn("@media(prefers-color-scheme:dark){.mu-card", MuPresent._css)
        self.assertNotIn("navigator.gpu", esm)
        self.assertNotIn("requestAdapter", esm)
        self.assertIn("!event.ctrlKey", esm)
        self.assertIn("!event.metaKey", esm)
        self.assertIn("allowXZoom", esm)
        self.assertIn("clampX", esm)
        self.assertIn("clip-path", esm)
        # Reset/export live in the menu, not as permanent header buttons.
        self.assertNotIn('<button data-a="reset">Reset</button>', esm)
        self.assertNotIn('<button data-a="export">Export SVG</button>', esm)

    def test_gallery_library_has_substantial_deterministic_samples(self):
        library = (ROOT / "lib" / "mu.soil").read_text()
        self.assertIn("mu/gallery-values \"sine\" 12000 250 96", library)
        self.assertIn("mu/gallery-values \"square\" 12000 250 96", library)
        self.assertIn("(audio/sine-sample i 8000 frequency 12000)", library)
        self.assertIn("(- 0 amplitude)", library)
        self.assertIn("mu/gallery-scatter-points-from 0 160", library)
        self.assertIn("mu/gallery-xy-points-from 0 128 20 64 250", library)
        self.assertIn("audio/mod", library)
        self.assertNotRegex(library, r"\(mod ")
        # Signal Lab uses honest seconds/Hz axes through the same Mu spec.
        self.assertIn("mu/time-series-spec", library)
        self.assertIn("mu/spectrum-spec", library)
        self.assertIn('"time (s)"', library)
        self.assertIn('"frequency (Hz)"', library)
        self.assertIn("mu/spectrum-points-from 0 magnitudes rate bins", library)
        self.assertIn("mu/reactive", library)
        self.assertIn("soil.mu.reactive.v1", library)
        self.assertIn("mu/control", library)
        self.assertIn('(defun mu/version () "2.1.0")', library)
        self.assertIn('(defun mu/capabilities ()', library)

    def test_versioned_data_and_mu_api_libraries(self):
        data = (ROOT / "lib" / "data.soil").read_text()
        api = (ROOT / "lib" / "mu_api.soil").read_text()
        for marker in (
            '(defun data/version () "1.0.0")',
            "(defun data/summary (xs)",
            "(defun data/histogram (xs bins)",
            "soil.data.summary.v1",
            "soil.data.histogram.v1",
            "data/bin-count",
        ):
            self.assertIn(marker, data)
        for marker in (
            "(defun mu/histogram (histogram opts)",
            "(defun mu/api-histogram-points (rows index out)",
            "soil:data@1.0.0",
        ):
            self.assertIn(marker, api)

    def test_versioned_mycelium_client_and_bars_widget(self):
        client = (ROOT / "lib" / "mycelium.soil").read_text()
        api = (ROOT / "lib" / "mu_api.soil").read_text()
        for marker in (
            '(defun mycelium/version () "1.0.0")',
            "(defun mycelium/count-observations (snapshot)",
            "(defun mycelium/overview-bundle (resources services frontdoor source)",
            "soil:mycelium@1.0.0",
        ):
            self.assertIn(marker, client)
        for marker in ("(defun mu/bars (title rows opts)", "mu/api-bar-points"):
            self.assertIn(marker, api)

    def test_versioned_numerics_and_waves_libraries(self):
        numerics = (ROOT / "lib" / "numerics.soil").read_text()
        waves = (ROOT / "lib" / "waves.soil").read_text()
        api = (ROOT / "lib" / "mu_api.soil").read_text()
        for marker in (
            '(defun numerics/version () "1.0.0")',
            "(defun numerics/rk4-step (f y t dt)",
            "(defun numerics/lorenz-run (initial sigma rho beta dt steps)",
            "(defun numerics/sensitivity-points (a b)",
            "(defun numerics/oscillator-error (dt steps)",
            "soil:numerics@1.0.0",
        ):
            self.assertIn(marker, numerics)
        for marker in (
            '(defun waves/version () "1.1.0")',
            "(defun waves/interference-field (sources nx ny x0 x1 y0 y1 wavelength speed t)",
            "(defun waves/standing-field (amplitude kx ky omega nx ny x0 x1 y0 y1 t)",
            "(defun waves/interference-live (opts)",
            "(defun waves/interference-sum-with (sources x y t k omega regularization)",
            "soil.field.scalar.v1",
            "soil:waves@1.1.0",
        ):
            self.assertIn(marker, waves)
        for marker in ("(defun mu/heatmap (field opts)", "(defun mu/xy-lines (title series opts)", "(defun mu/field (title experiment)", "(defun mu/animation-output (id scene)", '"heatmap"'):
            self.assertIn(marker, api)
        esm = MuPresent._esm
        for marker in ("FIELD_STOPS", "normalizeField", "drawField", "mu-field", "scalar field; hover cells"):
            self.assertIn(marker, esm)

    def test_no_second_renderer_or_debug_chrome(self):
        esm = MuPresent._esm
        for banned in ("renderer</b>", "points</b>", "mu-fallback-note", "mu-webgpu-style"):
            self.assertNotIn(banned, esm)


if __name__ == "__main__":
    unittest.main()
