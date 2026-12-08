#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Jupyter bridge to one existing Loam native live image.

This is not a second evaluator. Each cell is passed to the existing
``loamd image eval`` closed vocabulary for a named image, with the existing
actor/context ACL. The kernel never starts, patches, stops, or mutates an image;
it only sends the already-authorized image REPL command.

A kernelspec is bound to one image by environment:
  LOAM_IMAGE_ID, LOAM_IMAGE_ACTOR, LOAM_IMAGE_CONTEXT, LOAM_IMAGE_SOCKET,
  LOAMD_BIN, LOAM_IMAGE_DESKTOP, LOAM_IMAGE_ALLOW_MUTATION
"""
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

try:
    from canonical_kernel import Execution, field, parse_sexp, rich_data
except ImportError:  # pragma: no cover
    Execution = field = parse_sexp = rich_data = None

try:
    from loam_named_images import NamedImageManager, NamedImageError
    NAMED_IMAGES = True
except ImportError:  # pragma: no cover
    NamedImageManager = NamedImageError = None
    NAMED_IMAGES = False

try:
    from ipykernel.kernelbase import Kernel
except ImportError:  # pragma: no cover
    sys.stderr.write("ipykernel is required: pip install ipykernel\n")
    raise

IMAGE_ID = os.environ.get("LOAM_IMAGE_ID", "")
ACTOR = os.environ.get("LOAM_IMAGE_ACTOR", "")
CONTEXT = os.environ.get("LOAM_IMAGE_CONTEXT", "")
SOCKET = os.environ.get("LOAM_IMAGE_SOCKET", os.path.expanduser("~/.local/share/loam/loamd.sock"))
LOAMD = os.environ.get("LOAMD_BIN") or shutil.which("loamd") or "loamd"
DESKTOP = os.environ.get("LOAM_IMAGE_DESKTOP", "")
ALLOW_MUTATION = os.environ.get("LOAM_IMAGE_ALLOW_MUTATION", "0") == "1"
IMAGE_NAME = os.environ.get("LOAM_IMAGE_NAME", "")
IMAGE_SPORE = os.environ.get("LOAM_IMAGE_SPORE", "")
IMAGE_POLICY = os.environ.get("LOAM_IMAGE_POLICY", "persistent")
IMAGE_CREATE = os.environ.get("LOAM_IMAGE_CREATE", "1") == "1"
IMAGE_BIND_EXISTING = os.environ.get("LOAM_IMAGE_BIND_EXISTING", "0") == "1"
IMAGE_LINK_PROJECT = os.environ.get("LOAM_IMAGE_LINK_PROJECT", "")
IMAGE_WORKTREE_RECEIPT = os.environ.get("LOAM_IMAGE_WORKTREE_RECEIPT", "")
NAMED_HANDLE = None
NAMED_MANAGER = None
MUTATION_RE = re.compile(
    r"^\s*\((patch|clear|activate|rollback|rollback-artifact|replace)\b"
    r"|^\s*\(loam/image\s+(load|restore|reset)\b")


@dataclass
class ImageResult:
    ok: bool
    data: object = None
    error: str = None


def mutation_command(source):
    return MUTATION_RE.match(source or "") is not None


def image_eval_argv(source, image_id=None, actor=None, socket=None, loamd=None,
                    expected_generation=None):
    argv = [
        loamd or LOAMD, "image", "eval", image_id or IMAGE_ID, source,
        "--actor", actor or ACTOR, "--socket", socket or SOCKET,
    ]
    if expected_generation is not None:
        argv += ["--expect", str(expected_generation)]
    return argv


def ensure_named_image():
    """Acquire the declaration configured for this kernel, once, on first use.

    This is configuration, not notebook code execution: no cell is evaluated
    while acquiring, and a handle close never stops the shared image.
    """
    global NAMED_HANDLE, NAMED_MANAGER
    if NAMED_HANDLE is not None or not (IMAGE_NAME and IMAGE_SPORE):
        return NAMED_HANDLE
    if not NAMED_IMAGES:
        raise RuntimeError("loam_named_images is unavailable in this kernel installation")
    try:
        from loam_named_images import read_image_link
    except ImportError:  # pragma: no cover
        read_image_link = None
    NAMED_MANAGER = NamedImageManager(
        loamd=LOAMD, socket=SOCKET, actor=ACTOR, context=CONTEXT, desktop=DESKTOP,
    )
    if IMAGE_BIND_EXISTING:
        link = None
        if IMAGE_LINK_PROJECT and read_image_link:
            link = read_image_link(IMAGE_LINK_PROJECT, DESKTOP or "fpl")
        NAMED_HANDLE = NAMED_MANAGER.bind_existing(
            IMAGE_NAME or IMAGE_ID, IMAGE_ID, IMAGE_SPORE,
            context=CONTEXT, link=link,
            expected_generation=(int(os.environ["LOAM_IMAGE_EXPECT_GENERATION"])
                                 if os.environ.get("LOAM_IMAGE_EXPECT_GENERATION") else None),
        )
        if IMAGE_WORKTREE_RECEIPT:
            NAMED_HANDLE.metadata["worktree_receipt"] = IMAGE_WORKTREE_RECEIPT
    else:
        NAMED_HANDLE = NAMED_MANAGER.acquire(
            IMAGE_NAME, IMAGE_SPORE, policy=IMAGE_POLICY, create=IMAGE_CREATE,
        )
    return NAMED_HANDLE


def execute_image(source, image_id=None, actor=None, socket=None, loamd=None,
                  allow_mutation=None, timeout=20, expected_generation=None):
    """Run one closed image-REPL cell through the existing loamd runtime."""
    handle = ensure_named_image()
    image_id = image_id or (handle.image_id if handle else None) or IMAGE_ID
    actor = actor or ACTOR
    if not image_id or not actor:
        return ImageResult(False, error="kernel is not bound to a Loam image/actor")
    if allow_mutation is None:
        allow_mutation = ALLOW_MUTATION
    if mutation_command(source) and not allow_mutation:
        return ImageResult(
            False,
            error="mutation commands are disabled for this Jupyter image kernel",
        )
    try:
        result = subprocess.run(
            image_eval_argv(source, image_id, actor, socket, loamd, expected_generation),
            capture_output=True, text=True, timeout=timeout,
        )
    except Exception as error:
        return ImageResult(False, error=type(error).__name__ + ": " + str(error))
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        message = (result.stderr or result.stdout or "").strip()
        return ImageResult(False, error=message or "image runtime returned no JSON")
    if not isinstance(payload, dict):
        return ImageResult(False, error="image runtime returned an invalid response")
    if not payload.get("ok"):
        return ImageResult(False, error=str(payload.get("error") or "image runtime refused the command"))
    return ImageResult(True, data=payload.get("data"))


class LoamImageKernel(Kernel):
    implementation = "loam-image"
    implementation_version = "0.1.0"
    language = "soil"
    language_version = "0.1"
    language_info = {
        "name": "soil",
        "mimetype": "text/x-soil",
        "file_extension": ".soil",
        "codemirror_mode": {
            "name": "Common Lisp",
            "mime": "text/x-common-lisp",
        },
    }
    banner = "Soil live image (%s / %s)" % (
        IMAGE_NAME or IMAGE_ID or "unbound", ACTOR or "unbound"
    )

    @staticmethod
    def _rich_data(data):
        """Map a canonical repl-result string from an external image to MIME.

        This only parses the typed result already produced by core/image; it does
        not evaluate, read, or rewrite Soil source.
        """
        if not (rich_data and isinstance(data, dict)):
            return None
        result = data.get("result")
        if not isinstance(result, dict) or not isinstance(result.get("result"), str):
            return None
        text = result["result"]
        try:
            value = parse_sexp(text)
            if field(value, ":type") != "repl-result":
                return None
            descriptor = field(value, ":presentation")
            execution = Execution(True, text=field(value, ":text"), presentation=descriptor)
            return rich_data(execution)
        except Exception:
            return None

    def do_execute(self, code, silent, store_history=True, user_expressions=None,
                   allow_stdin=False, **_):
        try:
            global NAMED_HANDLE
            control = code.strip()
            active_handle = NAMED_HANDLE
            if control == "(loam/image detach)" and NAMED_HANDLE is not None:
                result = ImageResult(True, data=NAMED_HANDLE.detach())
                NAMED_HANDLE = None
            elif control == "(loam/image reattach)":
                if NAMED_HANDLE is not None:
                    NAMED_HANDLE.close()
                NAMED_HANDLE = None
                active_handle = ensure_named_image()
                result = ImageResult(True, data=active_handle.status())
            else:
                active_handle = ensure_named_image()
                if active_handle is not None:
                    # The handle checks the current epoch and principal before
                    # every cell, so a detached/reset handle is rejected. Controls
                    # still travel through the one canonical core/image server.
                    expected = None
                    if mutation_command(code) and active_handle.generation is not None:
                        expected = active_handle.generation
                    result = active_handle.evaluate(
                        code, allow_mutation=ALLOW_MUTATION, expected_generation=expected
                    )
                    if result.ok and mutation_command(code):
                        active_handle.refresh()
                else:
                    result = execute_image(code)
        except Exception as error:
            name = "LoamImageStale" if "stale" in type(error).__name__.lower() else "LoamImageError"
            return self._fail(name, str(error), silent)
        if not result.ok:
            name = "LoamImageDenied" if "authorized" in (result.error or "").lower() or "scope" in (result.error or "").lower() else "LoamImageError"
            return self._fail(name, result.error or "image command failed", silent)
        data = result.data
        if not silent:
            text = json.dumps(data, indent=2, sort_keys=True) if not isinstance(data, str) else data
            mime = data if isinstance(data, (dict, list)) else text
            rich = self._rich_data(data)
            result_text = None
            if isinstance(data, dict) and isinstance(data.get("result"), dict):
                candidate = data["result"].get("result")
                if isinstance(candidate, str):
                    result_text = candidate
            output = {"text/plain": result_text or text, "application/json": mime}
            if rich is not None:
                output = rich
            self.send_response(
                self.iopub_socket,
                "execute_result",
                {
                    "execution_count": self.execution_count,
                    "data": output,
                    "metadata": {
                        "loam_image": {
                            "id": (active_handle.image_id if active_handle is not None else IMAGE_ID),
                            "name": IMAGE_NAME,
                            "epoch": (active_handle.epoch if active_handle is not None else None),
                            "context": CONTEXT,
                            "desktop": DESKTOP,
                            "actor": ACTOR,
                        }
                    },
                },
            )
        return {"status": "ok", "execution_count": self.execution_count,
                "payload": [], "user_expressions": {}}

    def _fail(self, ename, evalue, silent):
        if not silent:
            self.send_response(
                self.iopub_socket, "error",
                {"ename": ename, "evalue": evalue, "traceback": [evalue]},
            )
        return {"status": "error", "execution_count": self.execution_count,
                "ename": ename, "evalue": evalue, "traceback": [evalue]}

    def do_is_complete(self, code):
        return {"status": "complete"}

    def do_interrupt(self):
        # Never stop or restart the shared image. Only the local Jupyter kernel
        # request is interrupted; the image runtime and other clients remain.
        return {"status": "ok"}

    def do_shutdown(self, restart):
        # Release only this local handle. Never stop the shared image: it is
        # owned by loamd and other clients may still be attached.
        global NAMED_HANDLE
        if NAMED_HANDLE is not None:
            NAMED_HANDLE.close()
            NAMED_HANDLE = None
        return {"status": "ok", "restart": restart}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp

    IPKernelApp.launch_instance(kernel_class=LoamImageKernel)
