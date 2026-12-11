# SPDX-License-Identifier: Apache-2.0
"""Direct tests for the canonical DevEx typed execution bridge.

These tests use the real prebuilt canonical Soil WASM runner and the canonical
source worktree. No marker, no Python-side Soil reader, no second evaluator.

    SOIL_CANONICAL_ROOT=$HOME/work/jupyter-soil-501257e2 \
    SOIL_WASM=$HOME/src/soil-rust-pilot/target/wasm32-wasip2/release/soil-wasm.wasm \
    SOIL_WASMTIME=$HOME/.local/opt/wasmtime-v48/wasmtime \
    /tmp/soil-jupyter-venv/bin/python -m unittest discover -s integrations/jupyter/tests -v
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import canonical_kernel as canonical  # noqa: E402

READY = (
    os.access(canonical.WASMTIME, os.X_OK)
    and os.path.exists(canonical.WASM)
    and os.path.exists(os.path.join(canonical.ROOT, "core/repl.soil"))
)


@unittest.skipUnless(READY, "canonical soil-wasm/wasmtime/source are unavailable")
class CanonicalProtocolTest(unittest.TestCase):
    def setUp(self):
        self.repl = canonical.CanonicalRepl()

    def tearDown(self):
        self.repl.close()

    def test_value_nil_and_persistent_definition(self):
        result = self.repl.execute("(+ 1 2)")
        self.assertTrue(result.ok)
        self.assertEqual(result.text, "3")
        result = self.repl.execute("(defun add-two (x) (+ x 2))")
        self.assertTrue(result.ok)
        self.assertEqual(result.text, "nil")
        result = self.repl.execute("(add-two 40)")
        self.assertTrue(result.ok)
        self.assertEqual(result.text, "42")
        result = self.repl.execute("nil")
        self.assertTrue(result.ok)
        self.assertEqual(result.text, "nil")

    def test_error_is_typed_and_image_recovers(self):
        result = self.repl.execute("(missing-function 1)")
        self.assertFalse(result.ok)
        self.assertEqual(result.kind, "load-error")
        self.assertIn("missing-function", result.message)
        result = self.repl.execute("(+ 5 6)")
        self.assertTrue(result.ok)
        self.assertEqual(result.text, "11")

    def test_native_reader_multiline_strings_comments_multiple_forms(self):
        result = self.repl.execute(
            "(defun add-three (x) ; comment\n  (+ x 3))\n(add-three 39)"
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.text, "42")
        result = self.repl.execute('(str "a;b\\nc")')
        self.assertTrue(result.ok)
        self.assertIn("a;b", result.text)
        self.assertIn("c", result.text)

    def test_language_info_maps_to_builtin_lisp_mode(self):
        info = canonical.SoilCanonicalKernel.language_info
        self.assertEqual(info["name"], "soil")
        self.assertEqual(info["mimetype"], "text/x-soil")
        self.assertEqual(info["file_extension"], ".soil")
        self.assertEqual(info["codemirror_mode"]["name"], "Common Lisp")
        self.assertEqual(info["codemirror_mode"]["mime"], "text/x-common-lisp")

    def test_interrupt_restarts_with_fresh_image(self):
        result = self.repl.execute("(defun keep (x) (+ x 1))")
        self.assertTrue(result.ok)
        self.repl.interrupt()
        result = self.repl.execute("(keep 41)")
        self.assertFalse(result.ok)
        result = self.repl.execute("(+ 1 2)")
        self.assertTrue(result.ok)
        self.assertEqual(result.text, "3")


if __name__ == "__main__":
    unittest.main(verbosity=2)
