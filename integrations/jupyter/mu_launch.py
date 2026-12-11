#!/usr/bin/env python3
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ipykernel.kernelapp import IPKernelApp
from mu_kernel import MuKernel
IPKernelApp.launch_instance(kernel_class=MuKernel)
