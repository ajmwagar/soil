# SPDX-License-Identifier: MIT OR Apache-2.0
"""Regression tests for the read-only FPL scrum Journal kernel."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import scrum_kernel  # noqa: E402


class ScrumKernelTest(unittest.TestCase):
    def test_clear_control_accepts_documented_comment(self):
        source = ("; Clear notebook outputs only. This does not reset the shared image or Records.\n"
                  "(scrum/clear)\n")
        self.assertTrue(scrum_kernel.is_clear_control(source))

    def test_clear_control_accepts_bare_control(self):
        self.assertTrue(scrum_kernel.is_clear_control("(scrum/clear)"))

    def test_clear_control_does_not_accept_a_report(self):
        self.assertFalse(scrum_kernel.is_clear_control('(scrum/report (project "x"))'))

    def test_report_requires_parameters(self):
        with self.assertRaises(ValueError):
            scrum_kernel.parse_config('(scrum/report (project "x"))')


if __name__ == "__main__":
    unittest.main(verbosity=2)
