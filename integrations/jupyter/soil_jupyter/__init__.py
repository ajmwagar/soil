# SPDX-License-Identifier: MIT OR Apache-2.0
"""Jupyter adapter for Soil.

The adapter never evaluates Soil itself. It starts one persistent `soil repl`
process and forwards cells to it; the Soil runtime remains the only evaluator.
"""

__version__ = "0.1.0"
