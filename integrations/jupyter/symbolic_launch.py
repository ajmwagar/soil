#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Launch the canonical Soil kernel with the bounded symbolic control bridge."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ipykernel.kernelapp import IPKernelApp  # noqa: E402

from symbolic_kernel import SymbolicKernel  # noqa: E402

IPKernelApp.launch_instance(kernel_class=SymbolicKernel)
