# SPDX-License-Identifier: MIT OR Apache-2.0
"""Fast unit tests for the adapter's transport helpers (no REPL required)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import soil_kernel as kernel  # noqa: E402


class NormalizeCellTest(unittest.TestCase):
    def test_multiline_definition_becomes_one_line(self):
        source = "(defun add-two (x) ; comment\n  (+ x 2))\n(add-two 40)\n"
        self.assertEqual(
            kernel.normalize_cell(source),
            "(defun add-two (x) (+ x 2)) (add-two 40)",
        )

    def test_semicolon_inside_string_is_not_a_comment(self):
        self.assertEqual(kernel.normalize_cell('(str "a;b")  ; trailing\n'), '(str "a;b")')

    def test_blank_and_comment_only_cells_are_empty(self):
        self.assertEqual(kernel.normalize_cell(" ; just a comment\n\n"), "")

    def test_literal_newline_in_string_is_rejected(self):
        with self.assertRaises(kernel.CellError):
            kernel.normalize_cell('(str "line one\nline two")')

    def test_unterminated_string_is_rejected(self):
        with self.assertRaises(kernel.CellError):
            kernel.normalize_cell('(str "unterminated')


class MissingReplTest(unittest.TestCase):
    def test_missing_repl_is_a_typed_error(self):
        repl = kernel.NativeRepl(["/nonexistent/soil-repl"], timeout=1)
        with self.assertRaises(kernel.ReplError):
            repl.execute("(+ 1 2)")
        repl.close()

    def test_repl_that_exits_at_startup_reports_stderr(self):
        argv = [sys.executable, "-c", "import sys; sys.stderr.write('boom\\n'); sys.exit(2)"]
        repl = kernel.NativeRepl(argv, timeout=1)
        with self.assertRaises(kernel.ReplError) as caught:
            repl.execute("(+ 1 2)")
        self.assertIn("boom", str(caught.exception))
        repl.close()

    def test_timeout_is_typed_and_process_is_stopped(self):
        argv = [sys.executable, "-c", "import time; time.sleep(5)"]
        repl = kernel.NativeRepl(argv, timeout=0.2)
        with self.assertRaises(kernel.ReplTimeout):
            repl.execute("(+ 1 2)")
        self.assertIsNone(repl.proc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
