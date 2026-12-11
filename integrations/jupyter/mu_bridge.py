#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Small transport bridge for the Mu preview Journal.

The typed widget form lives in the Jupyter kernel. Computation is executed by
the existing external Loam image via the reusable ``lib/mu.soil`` library; this
module does not evaluate Soil or draw plots itself.
"""
import hashlib
import json
import os
import subprocess

from loam_image_kernel import ImageResult, execute_image, LoamImageKernel

IMAGE_ID = os.environ.get("MU_IMAGE_ID", "journals-mu")
SOCKET = os.environ.get("MU_IMAGE_SOCKET", "/home/ajmwagar/tmp/loam-named-1209/loamd.sock")
LOAMD = os.environ.get("LOAMD_BIN", "/tmp/loamd-live")
ACTOR = os.environ.get("MU_IMAGE_ACTOR", "avery@fpl.dev")
MU_LIBRARY = os.environ.get("MU_LIBRARY", "/home/ajmwagar/work/jupyter-soil-501257e2/lib/mu.soil")


class MuBridge:
    def __init__(self):
        self.loaded = False
        self.last_run = None

    def status(self):
        result = subprocess.run(
            [LOAMD, "image", "status", IMAGE_ID, "--socket", SOCKET],
            capture_output=True, text=True, timeout=20,
        )
        try:
            return json.loads(result.stdout)
        except ValueError:
            return {"ok": False, "error": (result.stderr or result.stdout).strip()}

    def load(self):
        result = execute_image(
            f'(loam/image load "{MU_LIBRARY}")', image_id=IMAGE_ID, actor=ACTOR,
            socket=SOCKET, loamd=LOAMD, allow_mutation=True, timeout=30,
        )
        if not result.ok:
            raise RuntimeError(result.error or "Mu library load failed")
        self.loaded = True
        return result.data

    def render(self, mode, amplitude, frequency, count):
        if not self.loaded:
            self.load()
        source = ('(mu/plot "%s" %s %s %d '
                  '(presentation/inspect-ref "repl" 1 "mu:plot"))'
                  % (mode, amplitude, frequency, int(count)))
        result = execute_image(
            source, image_id=IMAGE_ID, actor=ACTOR, socket=SOCKET, loamd=LOAMD,
            allow_mutation=False, timeout=30,
        )
        if not result.ok:
            raise RuntimeError(result.error or "Mu render failed")
        rich = LoamImageKernel._rich_data(result.data)
        payload = {
            "image": IMAGE_ID,
            "mode": mode,
            "amplitude": amplitude,
            "frequency": frequency,
            "count": int(count),
            "source": source,
            "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "result": result.data,
        }
        self.last_run = payload
        return rich or {"text/plain": json.dumps(payload, indent=2, sort_keys=True)}
