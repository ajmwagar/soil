# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contract tests for the opt-in pure Mu reactive cell bridge."""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))

try:
    import mu_gallery_kernel as gallery
except ImportError as exc:  # pragma: no cover - optional integration deps
    gallery = None
    IMPORT_ERROR = exc


@unittest.skipIf(gallery is None, "Jupyter kernel dependencies are not installed")
class MuReactiveTest(unittest.TestCase):
    def bundle(self, **overrides):
        value = {
            "schema": "soil.mu.reactive.v1",
            "parameters": [
                {"id": "f1", "definition": "signallab/f1", "kind": "range",
                 "min": 50, "max": 3500, "step": 10, "value": 500},
            ],
            "outputs": [{"id": "scope", "kind": "plot", "spec": "{}"}],
        }
        value.update(overrides)
        return value

    def test_schema_and_parameter_bounds_are_typed(self):
        self.assertTrue(gallery.MuGalleryKernel._valid_reactive(self.bundle()))
        self.assertFalse(gallery.MuGalleryKernel._valid_reactive(self.bundle(schema="x")))
        bad = self.bundle()
        bad["parameters"][0]["id"] = "../escape"
        self.assertFalse(gallery.MuGalleryKernel._valid_reactive(bad))
        too_many = self.bundle()
        too_many["parameters"] = too_many["parameters"] * 20
        self.assertFalse(gallery.MuGalleryKernel._valid_reactive(too_many))

    def test_parameter_values_are_bounded_and_never_boolean(self):
        control = {"kind": "range", "min": 50, "max": 3500, "value": 500}
        self.assertEqual(gallery._coerce(control, "1000"), 1000)
        self.assertEqual(gallery._coerce(control, 1000.0), 1000)
        with self.assertRaises(ValueError):
            gallery._coerce(control, 4000)
        with self.assertRaises(ValueError):
            gallery._coerce(control, True)
        self.assertEqual(gallery._coerce({"kind": "text", "value": "x"}, "x^2"), "x^2")

    def test_symbol_and_string_literals_are_safe_transport(self):
        self.assertEqual(gallery._soil_literal(6), "6")
        self.assertEqual(gallery._soil_literal("a\"b"), '"a\\"b"')

    def test_mutating_reactive_source_is_recognized(self):
        self.assertTrue(gallery.mutation_command("(patch record 1)"))
        self.assertTrue(gallery.mutation_command('(loam/image load "x")'))
        self.assertFalse(gallery.mutation_command("(mu/reactive \"t\" nil nil nil)"))

    def test_animation_reactive_output_is_typed(self):
        bundle = self.bundle(outputs=[{"id": "field", "kind": "animation", "spec": {
            "schema": "soil.field.scalar.animation.v1",
            "model": {"kind": "two-source-interference@1", "evaluation": "wgsl-fragment",
                      "sources": [{"x": -0.04, "y": 0, "amplitude": 0.012, "phase": 0},
                                   {"x": 0.04, "y": 0, "amplitude": 0.012, "phase": 0}],
                      "wavelength_m": 0.02, "regularization_m": 0.005},
            "grid": {"nx": 128, "ny": 128, "x0": -0.15, "x1": 0.15, "y0": -0.15, "y1": 0.15},
        }}])
        self.assertTrue(gallery.MuGalleryKernel._valid_reactive(bundle))
        bad = self.bundle(outputs=[{"id": "field", "kind": "video", "spec": {}}])
        self.assertFalse(gallery.MuGalleryKernel._valid_reactive(bad))

    def test_live_notebook_is_declarative_and_hides_runtime_internals(self):
        path = ROOT / "integrations/jupyter/journals/WaveLabLive.ipynb"
        nb = json.loads(path.read_text())
        source = "".join("".join(cell.get("source", [])) for cell in nb["cells"])
        self.assertIn("(mu/field", source)
        self.assertIn("(waves/interference-live", source)
        self.assertIn("(wavelab/wavelength)", source)
        self.assertIn("wavelab_replay.html", source)
        self.assertNotIn("(mu/reactive", source)
        self.assertNotIn("soil.field.scalar.animation.v1", source)
        self.assertNotIn(":evaluation", source)
        self.assertNotIn(":probe", source)
        self.assertNotIn("wavenumber", source)
        self.assertNotIn("values-base64", source)
        code_lines = sum(len([line for line in "".join(cell.get("source", [])).splitlines() if line.strip()])
                         for cell in nb["cells"] if cell["cell_type"] == "code")
        self.assertLessEqual(code_lines, 12)
        self.assertEqual(nb["metadata"]["kernelspec"]["name"], "soil-wavelab-live")

    def test_signal_lab_has_real_controls_and_no_fake_note(self):
        nb = json.loads((ROOT / "integrations/jupyter/journals/SignalLab.ipynb").read_text())
        source = "".join("".join(cell.get("source", [])) for cell in nb["cells"])
        self.assertIn("(mu/signal-lab", source)
        self.assertIn("(signal/sine", source)
        self.assertIn("(signal/square", source)
        self.assertIn("(mu/control \"a1\"", source)
        self.assertNotIn("(defun dsp/", source)
        self.assertNotIn("no typed slider/event contract", source)
        self.assertLessEqual(sum(1 for cell in nb["cells"] if cell["cell_type"] == "code"), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
