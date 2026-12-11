# SPDX-License-Identifier: MIT OR Apache-2.0
"""Tests for per-image kernelspec installation from the owner policy."""
import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import install_loam_image as installer  # noqa: E402


def fake_loamd(tmp):
    path = Path(tmp) / "loamd"
    path.write_text(textwrap.dedent('''\
        #!/usr/bin/env python3
        import json, sys
        args = sys.argv[1:]
        image = args[2] if len(args) > 2 else ""
        actor = "other@fpl.dev" if image == "wrong" else "avery@fpl.dev"
        print(json.dumps({"ok": True, "data": {
            "view": {"principal_actor": actor, "id": image},
            "runtime": {"pid": 321, "generation": 2, "instance": "x" * 64,
                        "records_linked": True, "scopes": ["inspect", "call"]},
        }}))
        '''))
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="loam-kernel-install-")
        self.root = Path(self.tmp.name)
        self.spec_root = self.root / "kernels"
        self.loamd = fake_loamd(self.root)
        self.entry = {"label": "Soil live image · dev", "environment": "dev",
                      "context": "fpl-dev", "allowed_actions": ["inspect", "call", "attach"]}
        self.desk = {"allowed_images": ["dev", "prod"], "allow_prod": False}

    def tearDown(self):
        self.tmp.cleanup()

    def test_install_writes_env_and_does_not_copy_image_state(self):
        result = installer.install_one("dev", self.entry, "fpl", self.desk,
                                       "avery@fpl.dev", "/tmp/sock", self.loamd,
                                       self.spec_root)
        self.assertEqual(result["status"], "installed")
        spec = self.spec_root / "loam-dev"
        data = json.loads((spec / "kernel.json").read_text())
        self.assertEqual(data["env"]["LOAM_IMAGE_ID"], "dev")
        self.assertEqual(data["env"]["LOAM_IMAGE_CONTEXT"], "fpl-dev")
        self.assertEqual(data["env"]["LOAM_IMAGE_SOCKET"], "/tmp/sock")
        self.assertEqual(data["env"]["LOAM_IMAGE_ALLOW_MUTATION"], "0")
        self.assertTrue((spec / "loam_image_kernel.py").exists())
        self.assertFalse((spec / "records").exists())

    def test_prod_is_refused_by_default(self):
        entry = dict(self.entry, environment="prod")
        result = installer.install_one("prod", entry, "fpl", self.desk,
                                       "avery@fpl.dev", "/tmp/sock", self.loamd,
                                       self.spec_root)
        self.assertEqual(result["status"], "refused")
        self.assertIn("production", result["reason"])
        self.assertFalse((self.spec_root / "loam-prod").exists())

    def test_principal_mismatch_is_refused(self):
        result = installer.install_one("wrong", self.entry, "fpl", self.desk,
                                       "avery@fpl.dev", "/tmp/sock", self.loamd,
                                       self.spec_root)
        self.assertEqual(result["status"], "refused")
        self.assertIn("principal", result["reason"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
