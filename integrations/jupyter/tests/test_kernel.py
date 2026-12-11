# SPDX-License-Identifier: MIT OR Apache-2.0
"""Real jupyter_client protocol test for the installed kernelspec.

This is the provisional marker-adapter fallback test. It copies
kernel-fallback.json as the temporary kernelspec, starts a real kernel with
jupyter_client, and drives cells over the Jupyter message protocol. The
canonical typed-execution bridge is covered by test_canonical_kernel.py. It
requires jupyter_client/ipykernel and a Linux soil-repl:

    SOIL_REPL=/tmp/soil-jup-build/target/release/soil-repl \
    SOIL_ROOT=/tmp/soil-jup-build \
    /tmp/soil-jupyter-venv/bin/python -m unittest discover -s integrations/jupyter/tests -v
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPL = os.environ.get("SOIL_REPL", "")

try:
    from jupyter_client import KernelManager
except ImportError:  # pragma: no cover - skip on hosts without Jupyter
    KernelManager = None


@unittest.skipUnless(KernelManager is not None, "jupyter_client is not installed")
@unittest.skipUnless(REPL and os.access(REPL, os.X_OK), "SOIL_REPL is not an executable")
class KernelProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="soil-jupyter-protocol-")
        data = Path(cls.tmp.name)
        spec = data / "kernels" / "soil"
        spec.mkdir(parents=True)
        shutil.copy2(ROOT / "kernel-fallback.json", spec / "kernel.json")
        for name in ("launch.py", "soil_kernel.py"):
            shutil.copy2(ROOT / name, spec / name)
        # The kernelspec placeholder must survive the copy.
        json.loads((spec / "kernel.json").read_text())

        cls.env_backup = os.environ.get("JUPYTER_PATH")
        os.environ["JUPYTER_PATH"] = str(data)
        env = os.environ.copy()
        env["SOIL_REPL"] = REPL
        env["SOIL_KERNEL_TIMEOUT"] = "10"
        if os.environ.get("SOIL_ROOT"):
            env["SOIL_ROOT"] = os.environ["SOIL_ROOT"]
        cls.km = KernelManager(kernel_name="soil")
        cls.km.start_kernel(cwd=str(data), env=env)
        cls.kc = cls.km.client()
        cls.kc.start_channels()
        cls.kc.wait_for_ready(timeout=30)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.kc.stop_channels()
        finally:
            cls.km.shutdown_kernel(now=True)
            cls.tmp.cleanup()
            if cls.env_backup is None:
                os.environ.pop("JUPYTER_PATH", None)
            else:
                os.environ["JUPYTER_PATH"] = cls.env_backup

    def run_cell(self, code):
        msg_id = self.kc.execute(code)
        reply = self.kc.get_shell_msg(timeout=30)
        messages = []
        while True:
            message = self.kc.get_iopub_msg(timeout=30)
            if message.get("parent_header", {}).get("msg_id") != msg_id:
                continue
            messages.append(message)
            if (message["msg_type"] == "status"
                    and message["content"].get("execution_state") == "idle"):
                break
        return reply, messages

    @staticmethod
    def result_data(messages):
        return [message["content"]["data"] for message in messages
                if message["msg_type"] == "execute_result"]

    def test_cross_cell_state_and_nil_defun(self):
        reply, messages = self.run_cell("(defun add-two (x) (+ x 2))")
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages), [])
        reply, messages = self.run_cell("(add-two 40)")
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "42")
        reply, messages = self.run_cell('(str "hello from soil")')
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], '"hello from soil"')

    def test_multiline_definition_and_comment(self):
        reply, messages = self.run_cell(
            "(defun add-three (x) ; comment\n  (+ x 3))\n(add-three 39)\n"
        )
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "42")

    def test_error_is_reported_and_kernel_recovers(self):
        reply, messages = self.run_cell("(missing-function 1)")
        self.assertEqual(reply["content"]["status"], "error")
        errors = [message for message in messages if message["msg_type"] == "error"]
        self.assertTrue(errors)
        self.assertIn("missing-function", errors[-1]["content"]["evalue"])
        reply, messages = self.run_cell("(+ 5 6)")
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "11")

    def test_comment_only_cell_does_not_hang(self):
        reply, messages = self.run_cell(" ; nothing to evaluate\n")
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
