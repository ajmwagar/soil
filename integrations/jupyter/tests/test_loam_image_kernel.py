# SPDX-License-Identifier: MIT OR Apache-2.0
"""Unit tests for the existing-Loam-image Jupyter bridge."""
import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest
import unittest.mock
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


    def test_timeout_is_typed_and_does_not_claim_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "loamd"
            path.write_text(textwrap.dedent('''\
                #!/usr/bin/env python3
                import time
                time.sleep(5)
                '''))
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
            result = kernel.execute_image("(call)", image_id="dev", actor="avery@fpl.dev",
                                          socket="/tmp/sock", loamd=str(path), timeout=0.2)
            self.assertFalse(result.ok)
            self.assertEqual(result.kind, "timeout")
            self.assertIn("not replayed", result.error)

    def test_oversized_response_is_typed_not_a_kernel_death(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "loamd"
            path.write_text(textwrap.dedent('''\
                #!/usr/bin/env python3
                import sys
                sys.stdout.write("x" * 100000)
                '''))
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
            with unittest.mock.patch.object(kernel, "MAX_RESPONSE_BYTES", 128):
                result = kernel.execute_image("(call)", image_id="dev", actor="avery@fpl.dev",
                                              socket="/tmp/sock", loamd=str(path))
            self.assertFalse(result.ok)
            self.assertEqual(result.kind, "output-limit")
            self.assertIn("not replayed", result.error)

    def test_wasi_write_limit_is_classified(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "loamd"
            path.write_text(textwrap.dedent('''\
                #!/usr/bin/env python3
                import sys
                sys.stderr.write("Buffer too large for blocking-write-and-flush (expected at most 4096)")
                sys.exit(1)
                '''))
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
            result = kernel.execute_image("(call)", image_id="dev", actor="avery@fpl.dev",
                                          socket="/tmp/sock", loamd=str(path))
            self.assertFalse(result.ok)
            self.assertEqual(result.kind, "output-limit")
            self.assertIn("not replayed", result.error)

    def test_socket_loss_is_typed_with_reattach_notice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "loamd"
            path.write_text(textwrap.dedent('''\
                #!/usr/bin/env python3
                import sys
                sys.stderr.write("core/image exited")
                sys.exit(1)
                '''))
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
            result = kernel.execute_image("(call)", image_id="dev", actor="avery@fpl.dev",
                                          socket="/tmp/sock", loamd=str(path))
            self.assertFalse(result.ok)
            self.assertEqual(result.kind, "runtime-lost")
            self.assertIn("not replayed", result.error)
            self.assertIn("reattach", result.error)


    def test_inner_broken_pipe_is_typed_as_lost_not_generic_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "loamd"
            path.write_text(textwrap.dedent('''\
                #!/usr/bin/env python3
                import json
                print(json.dumps({"ok": True, "data": {"ok": False, "error": "Broken pipe (os error 32)"}}))
                '''))
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
            result = kernel.execute_image("(call)", image_id="dev", actor="avery@fpl.dev",
                                          socket="/tmp/sock", loamd=str(path))
            self.assertFalse(result.ok)
            self.assertEqual(result.kind, "runtime-lost")
            self.assertIn("reattach", result.error)

    def test_inner_eval_error_stays_runtime_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "loamd"
            path.write_text(textwrap.dedent('''\
                #!/usr/bin/env python3
                import json
                print(json.dumps({"ok": True, "data": {"ok": False, "error": "unknown form or function `x`"}}))
                '''))
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
            result = kernel.execute_image("(call)", image_id="dev", actor="avery@fpl.dev",
                                          socket="/tmp/sock", loamd=str(path))
            self.assertFalse(result.ok)
            self.assertEqual(result.kind, "runtime-error")

    def test_reattach_control_grammar(self):
        self.assertTrue(kernel.REATTACH_RE.match("(loam/image reattach)"))
        self.assertTrue(kernel.REATTACH_RE.match("(loam/image reattach :accept-state-loss)"))
        self.assertTrue(kernel.REATTACH_RE.match("(loam/image reattach :confirm-state-loss)"))
        self.assertFalse(kernel.REATTACH_RE.match("(loam/image reattach :other)"))
        self.assertFalse(kernel.REATTACH_RE.match("(loam/image reattach) (+ 1 2)"))

    def test_mutation_can_be_explicitly_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            loamd = fake_loamd(tmp)
            result = kernel.execute_image("(call)", image_id="dev", actor="avery@fpl.dev",
                                          socket="/tmp/sock", loamd=loamd, allow_mutation=True)
            self.assertTrue(result.ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
