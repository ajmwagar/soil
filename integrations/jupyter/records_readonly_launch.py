#!/usr/bin/env python3
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ipykernel.kernelapp import IPKernelApp
from records_readonly_kernel import RecordsReadOnlyKernel
IPKernelApp.launch_instance(kernel_class=RecordsReadOnlyKernel)
