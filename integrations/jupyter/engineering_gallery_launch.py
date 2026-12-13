#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
from engineering_gallery_kernel import EngineeringGalleryKernel
from ipykernel.kernelapp import IPKernelApp

IPKernelApp.launch_instance(kernel_class=EngineeringGalleryKernel)
