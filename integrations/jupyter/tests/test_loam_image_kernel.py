# SPDX-License-Identifier: MIT OR Apache-2.0
"""Unit tests for the existing-Loam-image Jupyter bridge."""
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

import loam_image_kernel as kernel  # noqa: E402


def fake_loamd(tmp):
    path = Path(tmp) / "loamd"
    path.write_text(textwrap.dedent('''\
        #!/usr/bin/env python3
        import json, sys
        args = sys.argv[1:]
        if args[:2] == ["image", "status"]:
            image = args[2]
            actor = "avery@fpl.dev" if image != "other" else "other@fpl.dev"
            print(json.dumps({"ok": True, "data": {
                "view": {"principal_actor": actor, "id": image},
                "runtime": {"pid": 123, "generation": 1, "instance": "i" * 64,
                            "records_linked": True, "scopes": ["inspect", "call"]},
            }}))
        elif args[:2] == ["image", "eval"]:
            image = args[2]
            source = args[3]
            actor = args[args.index("--actor") + 1]
            if actor != "avery@fpl.dev":
                print(json.dumps({"ok": False, "error": 'image repl is not authorized for actor "%s"' % actor}))
                sys.exit(1)
            print(json.dumps({"ok": True, "data": {"image": image, "source": source, "probe": 0}}))
        else:
            print(json.dumps({"ok": False, "error": "unexpected"}))
            sys.exit(2)
        '''))
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


class LoamImageKernelTest(unittest.TestCase):
    def test_success_and_argument_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            loamd = fake_loamd(tmp)
            result = kernel.execute_image("(call)", image_id="dev", actor="avery@fpl.dev",
                                          socket="/tmp/sock", loamd=loamd)
            self.assertTrue(result.ok)
            self.assertEqual(result.data["image"], "dev")
            self.assertEqual(result.data["source"], "(call)")

    def test_wrong_actor_is_typed_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            loamd = fake_loamd(tmp)
            result = kernel.execute_image("(call)", image_id="dev", actor="other@fpl.dev",
                                          socket="/tmp/sock", loamd=loamd)
            self.assertFalse(result.ok)
            self.assertIn("not authorized", result.error)

    def test_mutation_is_denied_before_runtime(self):
        result = kernel.execute_image("(patch record-count 7)", image_id="dev",
                                      actor="avery@fpl.dev", socket="/tmp/sock",
                                      loamd="/nonexistent/loamd", allow_mutation=False)
        self.assertFalse(result.ok)
        self.assertIn("mutation commands are disabled", result.error)

    def test_named_load_and_restore_are_mutations(self):
        for source in ('(loam/image load "/x")', '(loam/image restore "/x")'):
            result = kernel.execute_image(source, image_id="dev", actor="avery@fpl.dev",
                                          socket="/tmp/sock", loamd="/nonexistent/loamd",
                                          allow_mutation=False)
            self.assertFalse(result.ok)
            self.assertIn("mutation commands are disabled", result.error)

    def test_mutation_can_be_explicitly_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            loamd = fake_loamd(tmp)
            result = kernel.execute_image("(call)", image_id="dev", actor="avery@fpl.dev",
                                          socket="/tmp/sock", loamd=loamd, allow_mutation=True)
            self.assertTrue(result.ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
