#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Mu gallery kernel: Soil spec -> versioned Mu/Present Comm renderer."""
import hashlib
import json
import os
import sys

from mu_present import MuPresent
from mu_webgpu_present import MU_WEBGPU_RENDERER_VERSION, MuWebGpuPresent
from loam_image_kernel import execute_image

try:
    from ipykernel.kernelbase import Kernel
except ImportError:  # pragma: no cover
    raise

IMAGE_ID = os.environ.get("MU_IMAGE_ID", "journals-mu")
SOCKET = os.environ.get("MU_IMAGE_SOCKET", "/home/ajmwagar/tmp/loam-named-1209/loamd.sock")
LOAMD = os.environ.get("LOAMD_BIN", "/tmp/loamd-live")
ACTOR = os.environ.get("MU_IMAGE_ACTOR", "avery@fpl.dev")
RENDERER = os.environ.get("MU_RENDERER", "present-comm").strip().lower()
LIBRARY = os.environ.get("MU_LIBRARY", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "lib", "mu.soil")))


class MuGalleryKernel(Kernel):
    implementation = "soil-mu-gallery"
    implementation_version = "0.3.0"
    language = "soil"
    language_version = "0.1"
    language_info = {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil",
                     "codemirror_mode": {"name": "Common Lisp", "mime": "text/x-common-lisp"}}
    banner = "Soil Mu gallery · typed Soil spec + Present Comm renderer"

    def _ensure(self):
        result = execute_image(f'(loam/image load "{LIBRARY}")', image_id=IMAGE_ID,
                               actor=ACTOR, socket=SOCKET, loamd=LOAMD,
                               allow_mutation=True, timeout=30)
        if not result.ok:
            raise RuntimeError(result.error or "Mu library load failed")

    def do_execute(self, code, silent, store_history=True, user_expressions=None, allow_stdin=False, **_):
        source = code.strip()
        try:
            self._ensure()
            result = execute_image(source, image_id=IMAGE_ID, actor=ACTOR, socket=SOCKET,
                                   loamd=LOAMD, allow_mutation=False, timeout=30)
            if not result.ok:
                raise RuntimeError(result.error or "Mu spec failed")
            raw = result.data
            spec_text = raw.get("result", {}).get("result") if isinstance(raw, dict) else None
            if not isinstance(spec_text, str):
                raise RuntimeError("Soil did not return a typed plot spec")
            spec = json.loads(spec_text)
            widget_cls = MuWebGpuPresent if RENDERER in {"webgpu", "webgpu-present"} else MuPresent
            widget = widget_cls(spec=spec)
            self._mu_widget = widget
            if not silent:
                self.send_response(self.iopub_socket, "display_data", {
                    "data": {
                        "application/vnd.jupyter.widget-view+json": {
                            "model_id": widget.model_id, "version_major": 2, "version_minor": 0,
                        },
                        "application/json": spec,
                        "text/plain": f"Mu {spec.get('kind','plot')}: {spec.get('title','')}",
                    },
                    "metadata": {"mu": {"renderer": ("webgpu-present" if widget_cls is MuWebGpuPresent else "present-comm"),
                                        "version": (MU_WEBGPU_RENDERER_VERSION if widget_cls is MuWebGpuPresent else "0.2.0"),
                                        "source_sha256": hashlib.sha256(source.encode()).hexdigest()}},
                })
            return {"status": "ok", "execution_count": self.execution_count,
                    "payload": [], "user_expressions": {}}
        except Exception as error:
            msg = str(error)
            if not silent:
                self.send_response(self.iopub_socket, "error", {"ename": "MuGalleryError", "evalue": msg, "traceback": [msg]})
            return {"status": "error", "execution_count": self.execution_count,
                    "ename": "MuGalleryError", "evalue": msg, "traceback": [msg]}

    def do_is_complete(self, code):
        return {"status": "complete"}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=MuGalleryKernel)
