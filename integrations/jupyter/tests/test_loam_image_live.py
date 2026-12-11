# SPDX-License-Identifier: MIT OR Apache-2.0
"""Opt-in live test against an existing disposable loamd image socket."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import loam_image_kernel as kernel  # noqa: E402

ENABLED = os.environ.get("LOAM_IMAGE_LIVE_TEST") == "1"
IMAGE = os.environ.get("LOAM_IMAGE_ID", "dev")
ACTOR = os.environ.get("LOAM_IMAGE_ACTOR", "avery@fpl.dev")
SOCKET = os.environ.get("LOAM_IMAGE_SOCKET", "")
LOAMD = os.environ.get("LOAMD_BIN", "loamd")


@unittest.skipUnless(ENABLED and SOCKET, "LOAM_IMAGE_LIVE_TEST=1 and LOAM_IMAGE_SOCKET are required")
class LiveLoamImageTest(unittest.TestCase):
    def call(self, source, actor=ACTOR, allow_mutation=False):
        return kernel.execute_image(source, image_id=IMAGE, actor=actor,
                                    socket=SOCKET, loamd=LOAMD,
                                    allow_mutation=allow_mutation)

    def test_inspect_call_and_restart_neutral_guard(self):
        inspected = self.call("(inspect)")
        self.assertTrue(inspected.ok, inspected.error)
        self.assertIn("instance", inspected.data)
        called = self.call("(call)")
        self.assertTrue(called.ok, called.error)
        self.assertIn("probe", called.data)
        denied = self.call("(patch record-count 7)")
        self.assertFalse(denied.ok)
        self.assertIn("mutation commands are disabled", denied.error)

    def test_wrong_actor_is_denied_by_existing_runtime(self):
        result = self.call("(call)", actor="other@fpl.dev")
        self.assertFalse(result.ok)
        self.assertIn("not authorized", result.error)


if __name__ == "__main__":
    unittest.main(verbosity=2)
