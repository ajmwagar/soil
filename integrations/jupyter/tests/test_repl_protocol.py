# SPDX-License-Identifier: MIT OR Apache-2.0
"""Protocol tests against the real native soil-repl binary.

Set SOIL_REPL to a Linux soil-repl executable, for example:

    SOIL_REPL=/tmp/soil-jup-build/target/release/soil-repl \
    SOIL_ROOT=/tmp/soil-jup-build \
    python -m unittest discover -s integrations/jupyter/tests -v

The tests are skipped when SOIL_REPL is not set or is not executable. The
native REPL is started by the adapter; no fake REPL and no second evaluator is
used here.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import soil_kernel as kernel  # noqa: E402

REPL = os.environ.get("SOIL_REPL", "")


@unittest.skipUnless(REPL and os.access(REPL, os.X_OK), "SOIL_REPL is not an executable")
class NativeReplProtocolTest(unittest.TestCase):
    def setUp(self):
        self.repl = kernel.NativeRepl([REPL], timeout=10)

    def tearDown(self):
        self.repl.close()

    def test_value_and_cross_cell_state(self):
        text, err = self.repl.execute("(+ 1 2)")
        self.assertEqual((text, err), ("3", ""))
        text, err = self.repl.execute("(defun add-two (x) (+ x 2))")
        self.assertEqual((text, err), (None, ""))
        text, err = self.repl.execute("(add-two 40)")
        self.assertEqual((text, err), ("42", ""))

    def test_multiline_definition_with_comment(self):
        text, err = self.repl.execute(
            "(defun add-three (x) ; add three\n  (+ x 3))\n(add-three 39)\n"
        )
        self.assertEqual((text, err), ("42", ""))

    def test_error_is_reported_and_repl_recovers(self):
        text, err = self.repl.execute("(missing-function 1)")
        self.assertIsNone(text)
        self.assertIn("missing-function", err)
        text, err = self.repl.execute("(+ 5 6)")
        self.assertEqual((text, err), ("11", ""))

    def test_string_with_semicolon_and_escaped_quote(self):
        text, err = self.repl.execute('(str "a;b \\"c\\"")')
        self.assertEqual((text, err), ('"a;b \\"c\\""', ""))

    def test_literal_newline_in_string_is_rejected_before_repl(self):
        with self.assertRaises(kernel.CellError):
            self.repl.execute('(str "one\ntwo")')


if __name__ == "__main__":
    unittest.main(verbosity=2)
