# SPDX-License-Identifier: MIT OR Apache-2.0
"""Jupyter kernel for Soil's persistent native REPL."""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

from ipykernel.kernelbase import Kernel

from .repl import ASSET_ENV, SoilRepl, SoilTimeout


class SoilKernel(Kernel):
    implementation = "soil-jupyter"
    implementation_version = "0.1.0"
    language = "soil"
    language_version = "0.1"
    banner = "Soil native REPL"
    language_info = {
        "name": "soil",
        "mimetype": "text/x-soil",
        "file_extension": ".soil",
        "codemirror_mode": "scheme",
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.repl = SoilRepl()

    def do_execute(
        self,
        code,
        silent,
        store_history=True,
        user_expressions=None,
        allow_stdin=False,
        *args,
        **kwargs,
    ):
        try:
            result = self.repl.execute(code)
        except SoilTimeout as error:
            self._restart_quietly()
            return self._error("SoilTimeout", str(error))
        except Exception as error:
            message = str(error) or error.__class__.__name__
            self._restart_quietly()
            return self._error("SoilError", message)

        if not silent:
            if result.stderr:
                self.send_response(
                    self.iopub_socket,
                    "stream",
                    {"name": "stderr", "text": result.stderr},
                )
            if result.text is not None:
                data = {"text/plain": result.text}
                if result.presentation is not None:
                    image = _resolve_asset(result.presentation)
                    if image is not None:
                        data[result.presentation.media_type] = image
                self.send_response(
                    self.iopub_socket,
                    "execute_result",
                    {
                        "execution_count": self.execution_count,
                        "data": data,
                        "metadata": {},
                    },
                )
        return {
            "status": "ok",
            "execution_count": self.execution_count,
            "payload": [],
            "user_expressions": {},
        }

    def _error(self, name: str, message: str):
        self.send_response(
            self.iopub_socket,
            "error",
            {
                "ename": name,
                "evalue": message,
                "traceback": [message],
            },
        )
        return {
            "status": "error",
            "ename": name,
            "evalue": message,
            "traceback": [message],
        }

    def _restart_quietly(self) -> None:
        try:
            self.repl.restart()
        except Exception:
            # The next execute retries startup and reports the real failure.
            pass

    def do_interrupt(self):
        self.repl.interrupt()
        return {"status": "ok"}

    def do_shutdown(self, restart):
        self.repl.close()
        return {"status": "ok", "restart": restart}

    def do_is_complete(self, code):
        return {"status": "complete"}


def _resolve_asset(presentation) -> str | None:
    """Return base64 image bytes only for an explicitly authorized local asset.

    The REPL presentation descriptor never carries bytes, URLs, or paths. The
    user points at one asset with SOIL_JUPYTER_ASSET; we verify its digest,
    length, and magic before handing it to the notebook frontend.
    """
    raw_path = os.environ.get(ASSET_ENV)
    if not raw_path or presentation is None:
        return None
    path = Path(raw_path)
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) != presentation.byte_length:
        return None
    if hashlib.sha256(data).hexdigest() != presentation.sha256:
        return None
    if _sniff_image(data) != presentation.media_type:
        return None
    return base64.b64encode(data).decode("ascii")


def _sniff_image(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def main() -> None:
    from ipykernel.kernelapp import IPKernelApp

    IPKernelApp.launch_instance(kernel_class=SoilKernel)


if __name__ == "__main__":
    main()
