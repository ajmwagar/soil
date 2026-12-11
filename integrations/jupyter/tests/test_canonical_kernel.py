# SPDX-License-Identifier: MIT OR Apache-2.0
"""Real jupyter_client test for the canonical typed-execution kernel.

This test installs a temporary kernelspec pointing at the canonical launcher
and drives the actual Jupyter message protocol. It requires jupyter_client,
the canonical Soil source worktree, wasmtime, and soil-wasm.wasm.
"""
import base64
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CANONICAL_ROOT = os.environ.get("SOIL_CANONICAL_ROOT", os.path.expanduser(
    "~/work/jupyter-soil-501257e2"))
WASM = os.environ.get("SOIL_WASM", os.path.expanduser(
    "~/src/soil-rust-pilot/target/wasm32-wasip2/release/soil-wasm.wasm"))
WASMTIME = os.environ.get("SOIL_WASMTIME") or os.path.expanduser(
    "~/.local/opt/wasmtime-v48/wasmtime")

try:
    from jupyter_client import KernelManager
except ImportError:  # pragma: no cover
    KernelManager = None

READY = (
    KernelManager is not None
    and os.access(WASMTIME, os.X_OK)
    and os.path.exists(WASM)
    and os.path.exists(os.path.join(CANONICAL_ROOT, "core/repl.soil"))
)


@unittest.skipUnless(READY, "jupyter_client/canonical soil source/runner unavailable")
class CanonicalKernelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="soil-canonical-kernel-")
        data = Path(cls.tmp.name)
        spec = data / "kernels" / "soil-canonical"
        spec.mkdir(parents=True)
        for name in ("kernel.json", "canonical_launch.py", "canonical_kernel.py"):
            shutil.copy2(ROOT / name, spec / name)
        json.loads((spec / "kernel.json").read_text())
        cls.env_backup = os.environ.get("JUPYTER_PATH")
        os.environ["JUPYTER_PATH"] = str(data)
        env = os.environ.copy()
        env["SOIL_CANONICAL_ROOT"] = CANONICAL_ROOT
        env["SOIL_WASM"] = WASM
        env["SOIL_WASMTIME"] = WASMTIME
        env["SOIL_JUPYTER_TIMEOUT"] = "60"
        env.pop("SOIL_JUPYTER_STEPS", None)
        cls.env = env
        cls.km = KernelManager(kernel_name="soil-canonical")
        cls.km.start_kernel(cwd=str(data), env=env)
        cls.kc = cls.km.client()
        cls.kc.start_channels()
        cls.kc.wait_for_ready(timeout=60)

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
        reply = self.kc.get_shell_msg(timeout=60)
        messages = []
        while True:
            message = self.kc.get_iopub_msg(timeout=60)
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

    def test_language_info_requests_soil_highlighting(self):
        self.kc.kernel_info()
        reply = self.kc.get_shell_msg(timeout=30)
        info = reply["content"]["language_info"]
        self.assertEqual(info["name"], "soil")
        self.assertEqual(info["codemirror_mode"]["name"], "Common Lisp")
        self.assertEqual(info["codemirror_mode"]["mime"], "text/x-common-lisp")

    def test_persistent_defun_nil_and_value(self):
        reply, messages = self.run_cell("(defun add-two (x) (+ x 2))")
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "nil")
        reply, messages = self.run_cell("(add-two 40)")
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "42")
        reply, messages = self.run_cell("nil")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "nil")

    def test_multiline_native_reader(self):
        reply, messages = self.run_cell(
            "(defun add-three (x) ; comment\n  (+ x 3))\n(add-three 39)\n"
        )
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "42")

    def test_error_is_typed_and_kernel_recovers(self):
        reply, messages = self.run_cell("(missing-function 1)")
        self.assertEqual(reply["content"]["status"], "error")
        errors = [message for message in messages if message["msg_type"] == "error"]
        self.assertTrue(errors)
        self.assertIn("missing-function", errors[-1]["content"]["evalue"])
        reply, messages = self.run_cell("(+ 5 6)")
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "11")

    def test_rich_json_table_and_svg(self):
        reply, messages = self.run_cell(
            '(presentation/json-result (list (list :answer 42)) "{\\"answer\\":42}" '
            '(presentation/inspect-ref "repl" 1 "inspect:1:0"))'
        )
        self.assertEqual(reply["content"]["status"], "ok")
        data = self.result_data(messages)[-1]
        self.assertEqual(data["application/json"], {"answer": 42})
        self.assertEqual(data["text/plain"], '{"answer":42}')

        reply, messages = self.run_cell(
            '(presentation/table-result (quote table) "name value alpha 1" '
            '(list "name" "value") (list (list "alpha" "1")) '
            '(presentation/inspect-ref "repl" 1 "inspect:1:0"))'
        )
        self.assertEqual(reply["content"]["status"], "ok")
        data = self.result_data(messages)[-1]
        self.assertIn("<table", data["text/html"])
        self.assertIn("<td>alpha</td>", data["text/html"])

        svg = '<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>'
        code = ('(presentation/svg-result (quote svg) %s '
                '(presentation/inspect-ref "repl" 1 "inspect:1:0"))' % json.dumps(svg))
        reply, messages = self.run_cell(code)
        self.assertEqual(reply["content"]["status"], "ok")
        data = self.result_data(messages)[-1]
        self.assertEqual(data["image/svg+xml"], svg)

    def test_generated_audio_has_safe_playback_controls(self):
        reply, messages = self.run_cell(
            "(presentation/audio-result 'audio "
            "(audio/wav-base64 8000 440 40 12000) 8000 1 16 320 "
            "(presentation/inspect-ref \"repl\" 1 \"inspect:1:0\"))"
        )
        self.assertEqual(reply["content"]["status"], "ok")
        data = self.result_data(messages)[-1]
        raw = base64.b64decode(data["audio/wav"])
        self.assertEqual(raw[:4], b"RIFF")
        self.assertEqual(raw[8:12], b"WAVE")
        self.assertIn("<audio controls", data["text/html"])
        self.assertIn("data:audio/wav;base64,", data["text/html"])

    def test_restart_clears_image_and_stays_usable(self):
        reply, _ = self.run_cell("(defun restart-keep (x) (+ x 1))")
        self.assertEqual(reply["content"]["status"], "ok")
        self.km.restart_kernel(now=True)
        self.kc.wait_for_ready(timeout=60)
        reply, messages = self.run_cell("(restart-keep 1)")
        self.assertEqual(reply["content"]["status"], "error")
        reply, messages = self.run_cell("(+ 1 2)")
        self.assertEqual(reply["content"]["status"], "ok")
        self.assertEqual(self.result_data(messages)[-1]["text/plain"], "3")


if __name__ == "__main__":
    unittest.main(verbosity=2)
