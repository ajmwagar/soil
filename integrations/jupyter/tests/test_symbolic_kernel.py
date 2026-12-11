# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contract tests for the Journal bridge to the bounded SymEngine plugin."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))

import symbolic_kernel as symbolic  # noqa: E402


class SymbolicKernelTest(unittest.TestCase):
    def test_control_is_explicit_and_bounded(self):
        self.assertEqual(symbolic.SymbolicKernel._control('(math/derivative "x^2" "x")'),
                         ("derivative", ["x^2", "x"]))
        self.assertEqual(symbolic.SymbolicKernel._control('(math/plot "x^2" "x" -1 1 21)'),
                         ("plot", ["x^2", "x", "-1", "1", "21"]))
        self.assertIsNone(symbolic.SymbolicKernel._control("(+ 1 2)"))
        self.assertIsNone(symbolic.SymbolicKernel._control("(math/unknown \"x\")"))

    def test_plot_uses_exact_derivative_and_approximate_samples_without_python_cas(self):
        calls = []

        def fake(operation, *args):
            calls.append((operation, args))
            if operation == "derivative":
                return {"ok": True, "expression": "2*x", "precision": "exact"}
            return {"ok": True, "samples": [{"x": -1.0, "y": 1.0}, {"x": 1.0, "y": 1.0}]}

        with mock.patch.object(symbolic, "command", side_effect=fake):
            spec = symbolic.plot_spec("x^2", "x", -1.0, 1.0, 2)
        self.assertEqual(spec["schema"], "soil.mu.plot.v1")
        self.assertEqual(spec["kind"], "line")
        self.assertEqual([item["name"] for item in spec["series"]], ["f", "f′"])
        self.assertEqual(spec["series"][1]["points"], [[-1.0, 1.0], [1.0, 1.0]])
        self.assertEqual([call[0] for call in calls], ["derivative", "sample", "sample"])

    def test_reactive_plot_declares_typed_mu_controls(self):
        with mock.patch.object(symbolic, "plot_spec", return_value={
                "schema": "soil.mu.plot.v1", "kind": "line", "title": "t", "series": []}):
            spec = symbolic.reactive_plot_spec("x^2", "x", -1.0, 1.0, 41)
        self.assertEqual([item["id"] for item in spec["controls"]],
                         ["expression", "start", "end", "count"])
        self.assertEqual(spec["controls"][0]["kind"], "text")
        self.assertEqual(spec["controls"][3]["kind"], "range")
        self.assertEqual(spec["controls"][3]["value"], 41)

    def test_timeout_is_typed_and_marks_recovery(self):
        completed = mock.Mock(returncode=2, stdout='{"ok": false, "error": "Timeout"}\n', stderr="")
        with mock.patch.object(symbolic.subprocess, "run", return_value=completed):
            value = symbolic.command("derivative", "x^2", "x")
        self.assertFalse(value["ok"])
        self.assertEqual(value["error"], "timeout")
        self.assertEqual(value["typed"], "timeout")

    def test_wit_keeps_exact_approximate_and_limits_typed(self):
        text = (ROOT / "spores/symengine-math/wit/symbolic.wit").read_text()
        for marker in ("enum precision", "exact", "approximate", "record limits",
                       "timeout", "derivative: func", "simplify: func", "substitute: func",
                       "evaluate: func", "sample: func"):
            self.assertIn(marker, text)
        self.assertIn("limits-exceeded", text)
        self.assertIn("max-expression-bytes", text)

    def test_mathlab_notebook_uses_same_installed_controls(self):
        nb = json.loads((ROOT / "integrations/jupyter/journals/MathLab.ipynb").read_text())
        sources = "".join("".join(cell.get("source", [])) for cell in nb["cells"])
        self.assertIn('(math/derivative "x^3 - 3*x + 1" "x")', sources)
        self.assertIn('(math/reactive-plot "x^3 - 3*x + 1" "x" -2.5 2.5 121)', sources)
        self.assertIn("hard, preemptive per-operation timeout", sources)
        self.assertIn("not Mathematica equivalence", sources)
        self.assertNotIn("numpy", sources.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
