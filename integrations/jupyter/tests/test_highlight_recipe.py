# SPDX-License-Identifier: MIT OR Apache-2.0
"""Recipe test: kernelspec metadata gets Lisp highlighting without losing env."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import install_highlight  # noqa: E402


class HighlightRecipeTest(unittest.TestCase):
    def test_install_preserves_argv_env_and_adds_language_info(self):
        with tempfile.TemporaryDirectory(prefix="soil-highlight-recipe-") as tmp:
            spec = Path(tmp) / "kernels" / "soil"
            spec.mkdir(parents=True)
            original = {
                "argv": ["python", "{resource_dir}/canonical_launch.py", "-f", "{connection_file}"],
                "display_name": "Soil (canonical typed execution)",
                "language": "soil",
                "env": {"SOIL_CANONICAL_ROOT": "/canonical"},
            }
            (spec / "kernel.json").write_text(json.dumps(original))
            (spec / "canonical_kernel.py").write_text("# old bridge\n")
            before_json = (spec / "kernel.json").read_bytes()
            result = install_highlight.install(spec, ROOT / "canonical_kernel.py")
            installed = json.loads((spec / "kernel.json").read_text())
            self.assertEqual(result["action"], "installed")
            self.assertEqual((spec / "kernel.json").read_bytes(), before_json)
            self.assertEqual(installed, original)
            self.assertEqual(result["language_info"]["name"], "soil")
            self.assertEqual(result["language_info"]["mimetype"], "text/x-soil")
            self.assertEqual(result["language_info"]["codemirror_mode"]["name"], "Common Lisp")
            self.assertEqual(result["language_info"]["codemirror_mode"]["mime"], "text/x-common-lisp")
            self.assertEqual(len(result["backups"]), 1)
            self.assertIn("codemirror_mode", (spec / "canonical_kernel.py").read_text())
            for backup in result["backups"]:
                self.assertTrue(Path(backup).exists())

    def test_dry_run_changes_nothing(self):
        with tempfile.TemporaryDirectory(prefix="soil-highlight-dry-") as tmp:
            spec = Path(tmp)
            original = {"argv": ["python"], "display_name": "Soil", "language": "soil"}
            (spec / "kernel.json").write_text(json.dumps(original))
            before = (spec / "kernel.json").read_bytes()
            result = install_highlight.install(spec, ROOT / "canonical_kernel.py", dry_run=True)
            self.assertEqual(result["action"], "would install")
            self.assertEqual((spec / "kernel.json").read_bytes(), before)
            self.assertFalse((spec / "canonical_kernel.py").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
