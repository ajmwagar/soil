# SPDX-License-Identifier: MIT OR Apache-2.0
"""Opt-in live test for two disposable Loam images with independent state."""
import json
import os
import subprocess
import unittest

ENABLED = os.environ.get("LOAM_IMAGE_ISOLATION_TEST") == "1"
LOAMD = os.environ.get("LOAMD_BIN", "loamd")
SOCKET = os.environ.get("LOAM_IMAGE_SOCKET", "")
SPORE = os.environ.get("LOAM_IMAGE_SPORE", "")
ACTOR = os.environ.get("LOAM_IMAGE_ACTOR", "avery@fpl.dev")


@unittest.skipUnless(ENABLED and SOCKET and SPORE,
                     "LOAM_IMAGE_ISOLATION_TEST=1, LOAM_IMAGE_SOCKET, LOAM_IMAGE_SPORE required")
class IsolationTest(unittest.TestCase):
    def run_loamd(self, *args, check=False):
        result = subprocess.run([LOAMD, *args, "--socket", SOCKET],
                                capture_output=True, text=True, timeout=30)
        payload = json.loads(result.stdout)
        if check and not payload.get("ok"):
            self.fail(payload.get("error") or "loamd failed")
        return payload

    def setUp(self):
        for image in ("iso-a", "iso-b"):
            self.run_loamd("image", "stop", image)
        self.run_loamd("image", "start", SPORE, "--id", "iso-a", "--context", "iso-a", check=True)
        self.run_loamd("image", "start", SPORE, "--id", "iso-b", "--context", "iso-b", check=True)

    def tearDown(self):
        for image in ("iso-a", "iso-b"):
            self.run_loamd("image", "stop", image)

    def test_patch_one_image_does_not_change_the_other(self):
        a0 = self.run_loamd("image", "eval", "iso-a", "(call)", "--actor", ACTOR, check=True)
        b0 = self.run_loamd("image", "eval", "iso-b", "(call)", "--actor", ACTOR, check=True)
        self.assertEqual(a0["data"]["probe"], 0)
        self.assertEqual(b0["data"]["probe"], 0)
        patched = self.run_loamd("image", "eval", "iso-a", "(patch record-count 7)",
                                 "--actor", ACTOR, "--expect", "1", check=True)
        self.assertEqual(patched["data"]["generation"], 2)
        a1 = self.run_loamd("image", "eval", "iso-a", "(call)", "--actor", ACTOR, check=True)
        b1 = self.run_loamd("image", "eval", "iso-b", "(call)", "--actor", ACTOR, check=True)
        self.assertEqual(a1["data"]["probe"], 7)
        self.assertEqual(b1["data"]["probe"], 0)
        denied = self.run_loamd("image", "eval", "iso-a", "(call)", "--actor", "other@fpl.dev")
        self.assertFalse(denied["ok"])
        self.assertIn("not authorized", denied["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
