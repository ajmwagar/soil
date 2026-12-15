#!/usr/bin/env python3
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ipykernel.kernelapp import IPKernelApp
from hysteresis_kernel import HysteresisKernel
IPKernelApp.launch_instance(kernel_class=HysteresisKernel)
