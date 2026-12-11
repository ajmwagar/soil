#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Portable Soil kernel launcher.

The artifact is self-contained: canonical Soil source modules, pinned
``soil-wasm.wasm`` and a platform-tagged wasmtime binary live beside this file.
Environment variables may override the bundle for an owner-managed install, but
no ambient checkout or binary path is required.
"""
import os
import platform
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def platform_tag():
    system = sys.platform
    machine = platform.machine().lower()
    if system.startswith("linux"):
        system = "linux"
    elif system == "darwin":
        system = "darwin"
    machine = {
        "amd64": "x86_64",
        "x86-64": "x86_64",
        "aarch64": "arm64",
        "arm64": "arm64",
    }.get(machine, machine)
    return "%s-%s" % (system, machine)


def resolve_wasmtime():
    if os.environ.get("SOIL_WASMTIME"):
        return os.environ["SOIL_WASMTIME"]
    tag = platform_tag()
    candidates = [
        os.path.join(HERE, "bin", "wasmtime-" + tag),
        os.path.join(HERE, "bin", "wasmtime"),
        shutil.which("wasmtime"),
    ]
    for candidate in candidates:
        if candidate and os.access(candidate, os.X_OK):
            return candidate
    return None


WASMTIME = resolve_wasmtime()
if not WASMTIME:
    sys.stderr.write(
        "soil portable kernel: no wasmtime for %s; set SOIL_WASMTIME or "
        "bundle bin/wasmtime-%s\n" % (platform_tag(), platform_tag())
    )
    raise SystemExit(2)

os.environ.setdefault("SOIL_CANONICAL_ROOT", os.path.join(HERE, "share", "soil-canonical"))
os.environ.setdefault("SOIL_WASM", os.path.join(HERE, "share", "soil-wasm.wasm"))
os.environ.setdefault("SOIL_WASMTIME", WASMTIME)
# Bundled multimedia cells do not need ambient VFS. An owner may still set a
# VFS root explicitly for richer artifacts.
os.environ.setdefault("SOIL_JUPYTER_VFS_ROOT", os.path.join(HERE, "share", "vfs"))

sys.path.insert(0, HERE)
from ipykernel.kernelapp import IPKernelApp  # noqa: E402
from canonical_kernel import SoilCanonicalKernel  # noqa: E402

IPKernelApp.launch_instance(kernel_class=SoilCanonicalKernel)
