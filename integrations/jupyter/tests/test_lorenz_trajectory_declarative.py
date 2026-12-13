# SPDX-License-Identifier: MIT OR Apache-2.0
"""Regression gate for the corrected declarative LorenzTrails notebook/kernel."""
import json
import pathlib
import unittest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NB = ROOT / "integrations/jupyter/journals/LorenzTrails.ipynb"
KERNEL = ROOT / "integrations/jupyter/mu_gallery_kernel.py"
NUMERICS = ROOT / "lib/numerics.soil"
MU_API = ROOT / "lib/mu_api.soil"


class LorenzTrajectoryDeclarativeTest(unittest.TestCase):
    def setUp(self):
        self.nb = json.loads(NB.read_text())
        self.code = "".join("".join(c.get("source", [])) for c in self.nb["cells"] if c["cell_type"] == "code")

    def test_notebook_is_soil_only_and_declarative(self):
        self.assertEqual(self.nb["metadata"]["kernelspec"]["name"], "soil-mu-3d-1212")
        self.assertIn("(mu/trajectory3d", self.code)
        self.assertIn("(numerics/lorenz-live", self.code)
        self.assertIn("(lorenz/rho)", self.code)
        self.assertNotIn("import ", self.code)
        self.assertNotIn("from ", self.code)
        self.assertNotIn("TrajectoryComputeBridge", self.code)
        self.assertNotIn("replace_scene", self.code)
        lines = [line for line in self.code.splitlines() if line.strip()]
        self.assertLessEqual(len(lines), 10)

    def test_static_fallback_is_saved_without_widget_dependency(self):
        outputs = [o for c in self.nb["cells"] if c["cell_type"] == "code" for o in c.get("outputs", [])]
        data = [o.get("data", {}) for o in outputs if isinstance(o, dict)]
        self.assertTrue(any("image/png" in d and "image/svg+xml" in d for d in data))
        self.assertTrue(any("application/vnd.mu.trajectory3d.v1+json" in d for d in data))
        self.assertFalse(any("application/vnd.jupyter.widget-view+json" in d for d in data))

    def test_kernel_has_separate_loader_and_version_probe_and_trajectory_output(self):
        source = KERNEL.read_text()
        self.assertIn("loader receipt", source)
        self.assertIn("versions = re.findall", source)
        self.assertIn('"trajectory3d"', source)
        self.assertIn("MuTrajectory3D", source)
        self.assertIn("validate_trajectory_scene", source)

    def test_libraries_expose_declarative_lorenz_and_generic_trajectory(self):
        numerics = NUMERICS.read_text()
        self.assertIn("(defun numerics/lorenz-live (opts)", numerics)
        self.assertIn("(defun numerics/lorenz-trails", numerics)
        self.assertIn('"lorenz/beta"', numerics)
        self.assertIn('"beta"', numerics)
        api = MU_API.read_text()
        self.assertIn("(defun mu/trajectory3d (title experiment)", api)
        self.assertIn("(defun mu/trajectory3d-output (id scene)", api)

    def test_live_notebook_has_beta_perturbation_and_cached_restore(self):
        nb = json.loads((ROOT / "integrations/jupyter/journals/ChaosLabLive.ipynb").read_text())
        source = "".join("".join(cell.get("source", [])) for cell in nb["cells"])
        self.assertIn("(defun lorenz/beta", source)
        self.assertIn("(defun lorenz/epsilon", source)
        self.assertIn("(list :beta (lorenz/beta))", source)
        self.assertIn("(list :epsilon (lorenz/epsilon))", source)
        self.assertIn("Safe pure restore", source)
        self.assertIn("lorenz_trajectory_replay.html", source)
        self.assertIn("chaoslab-live-poster.png", source)
        self.assertNotIn("TrajectoryComputeBridge", source)
        self.assertNotIn("import ", source)
        self.assertEqual(nb["metadata"]["kernelspec"]["name"], "soil-mu-3d-1212")


if __name__ == "__main__":
    unittest.main()
