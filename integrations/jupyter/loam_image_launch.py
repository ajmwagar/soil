#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Launch one Loam live-image Jupyter kernel from any cwd."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ipykernel.kernelapp import IPKernelApp  # noqa: E402

from loam_image_kernel import LoamImageKernel  # noqa: E402

IPKernelApp.launch_instance(kernel_class=LoamImageKernel)
