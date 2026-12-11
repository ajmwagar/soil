#!/usr/bin/env python3
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ipykernel.kernelapp import IPKernelApp
from scrum_kernel import ScrumKernel
IPKernelApp.launch_instance(kernel_class=ScrumKernel)
