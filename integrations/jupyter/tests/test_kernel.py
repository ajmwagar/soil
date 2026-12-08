# SPDX-License-Identifier: MIT OR Apache-2.0
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from jupyter_client import KernelManager

ROOT = Path(__file__).resolve().parents[3]
IMAGE = ROOT / "site" / "og.png"


class KernelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="soil-jupyter-test-")
        data = Path(cls.tmp.name)
        spec = data / "kernels" / "soil"
        spec.mkdir(parents=True)
        (spec / "kernel.json").write_text(
            json.dumps(
                {
                    "argv": [sys.executable, "-m", "soil_jupyter.kernel", "-f", "{connection_file}"],
                    "display_name": "Soil test",
                    "language": "soil",
                }
            )
        )
        old_path = os.environ.get("JUPYTER_PATH")
        os.environ["JUPYTER_PATH"] = str(data)
        cls.env_backup = {key: os.environ.get(key) for key in ("JUPYTER_PATH",)}
        cls.km = KernelManager(kernel_name="soil")
        cls.km.start_kernel(cwd=str(ROOT), env=cls._kernel_env())
        cls.kc = cls.km.client()
        cls.kc.start_channels()
        cls.kc.wait_for_ready(timeout=30)

    @classmethod
    def _kernel_env(cls):
        env = os.environ.copy()
        env["SOIL_JUPYTER_PRELOAD"] = os.pathsep.join(
            [str(ROOT / "std" / "wasi" / "stdio.soil"), str(ROOT / "tools" / "devex" / "presentation.soil")]
        )
        env["SOIL_JUPYTER_ASSET"] = str(IMAGE)
        return env

    @classmethod
    def tearDownClass(cls):
        cls.kc.stop_channels()
        cls.km.shutdown_kernel(now=True)
        cls.tmp.cleanup()
        if cls.env_backup["JUPYTER_PATH"] is None:
            os.environ.pop("JUPYTER_PATH", None)
        else:
            os.environ["JUPYTER_PATH"] = cls.env_backup["JUPYTER_PATH"]

    def run_cell(self, code):
        msg_id = self.kc.execute(code)
        reply = self.kc.get_shell_msg(timeout=30)
        messages = []
        while True:
            message = self.kc.get_iopub_msg(timeout=30)
            if message.get("parent_header", {}).get("msg_id") != msg_id:
                continue
            messages.append(message)
            if (
                message["msg_type"] == "status"
                and message["content"].get("execution_state") == "idle"
            ):
                break
        return reply, messages

    @staticmethod
    def result_data(messages):
        return [
            message["content"]["data"]
            for message in messages
            if message["msg_type"] == "execute_result"
        ]

    def test_cross_cell_state_and_plain_output(self):
        reply, messages = self.run_cell("(defun add-two (x) (+ x 2))")
        self.assertEqual(reply["content"]["status"], "ok")
        reply, messages = self.run_cell("(add-two 40)")
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "42")
        reply, messages = self.run_cell('"hello from soil"')
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "hello from soil")

    def test_error_is_reported_and_kernel_recovers(self):
        reply, messages = self.run_cell("(missing-function 1)")
        self.assertEqual(reply["content"]["status"], "error")
        errors = [message for message in messages if message["msg_type"] == "error"]
        self.assertTrue(errors)
        self.assertIn("missing-function", errors[-1]["content"]["evalue"])
        reply, messages = self.run_cell("(+ 5 6)")
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "11")

    def test_existing_presentation_becomes_image_mime(self):
        payload = IMAGE.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        code = (
            "(presentation/image-result 'image "
            f'"{digest}" "image/png" {len(payload)} 1200 630 "Soil OG" '
            '(presentation/inspect-ref "repl" 1 "inspect:1:0"))'
        )
        reply, messages = self.run_cell(code)
        self.assertEqual(reply["content"]["status"], "ok")
        data = self.result_data(messages)[-1]
        self.assertEqual(data["text/plain"], "[image/png 1200x630 · Soil OG · " + digest[:12] + "…]")
        self.assertIn("image/png", data)
        self.assertTrue(data["image/png"])


if __name__ == "__main__":
    unittest.main()
