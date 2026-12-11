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
import hashlib
import json
import os
import re
import selectors
import shutil
import subprocess
import sys
import time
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
# Bound the bridge's own buffer. The host chunks WASI writes correctly, but a
# pathological result must still never grow the kernel until the OOM killer runs.
MAX_RESPONSE_BYTES = int(os.environ.get("LOAM_IMAGE_MAX_RESPONSE_BYTES", str(32 * 1024 * 1024)))
MAX_ERROR_BYTES = 8192
METRICS_FILE = os.environ.get("LOAM_IMAGE_METRICS_FILE", "")
MUTATION_RE = re.compile(
    r"^\s*\((patch|clear|activate|rollback|rollback-artifact|replace)\b"
    r"|^\s*\(loam/image\s+(load|restore|reset)\b")
REATTACH_RE = re.compile(
    r"^\s*\(loam/image\s+reattach(?:\s+(:accept-state-loss|:confirm-state-loss))?\s*\)\s*$"
)


@dataclass
class ImageResult:
    ok: bool
    data: object = None
    error: str = None
    kind: str = None


def _clip(text, limit=MAX_ERROR_BYTES):
    text = (text or "").strip()
    if len(text) > limit:
        return text[:limit] + "… [truncated]"
    return text


def _failure(kind, message):
    return ImageResult(False, error=_clip(message), kind=kind)


def _classify_image_error(message):
    """Classify an image-originated error message without killing the kernel."""
    detail = _clip(message)
    lowered = detail.lower()
    if "buffer too large for blocking-write-and-flush" in lowered:
        return _failure(
            "output-limit",
            "image runtime rejected an oversized response (WASI write limit); "
            "the cell was not delivered and image state was not replayed",
        )
    if any(token in lowered for token in (
        "broken pipe", "connection reset", "connection refused",
        "core/image exited", "no such file or directory", "socket",
    )):
        return _failure(
            "runtime-lost",
            (detail or "image runtime socket closed") +
            " — shared image state may be lost; the cell was not replayed. "
            "Run (loam/image reattach) to reconnect, or restart the kernel.",
        )
    return _failure("runtime-error", detail or "image runtime refused the command")


def _classify_runtime_failure(returncode, stdout, stderr):
    """Turn runtime/protocol text into a typed error without killing the kernel."""
    decode = lambda value: value.decode("utf-8", "replace") if isinstance(value, bytes) else (value or "")
    detail = decode(stderr) or decode(stdout)
    classified = _classify_image_error(detail)
    if classified.kind != "runtime-error":
        return classified
    return _failure(
        "runtime-exit",
        f"image runtime exited with status {returncode}: " + (_clip(detail) or "no diagnostic"),
    )


def _run_bounded(argv, timeout, limit):
    """Run one image-eval CLI call with a hard time and output bound.

    The CLI child is not the shared image server; killing it on timeout or
    oversized output never stops the shared image or any other client.
    """
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=False, bufsize=0,
        )
    except OSError as error:
        return "unavailable", b"", str(error).encode()
    selector = selectors.DefaultSelector()
    selector.register(proc.stdout, selectors.EVENT_READ)
    selector.register(proc.stderr, selectors.EVENT_READ)
    stdout, stderr = bytearray(), bytearray()
    deadline = time.monotonic() + timeout
    try:
        while True:
            running = proc.poll() is None
            if not running:
                # Drain whatever is already buffered after exit.
                for stream, target in ((proc.stdout, stdout), (proc.stderr, stderr)):
                    try:
                        while True:
                            chunk = os.read(stream.fileno(), 65536)
                            if not chunk:
                                break
                            target += chunk
                    except (BlockingIOError, OSError):
                        pass
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                proc.kill()
                proc.wait(timeout=2)
                return "timeout", bytes(stdout), bytes(stderr)
            for key, _ in selector.select(min(0.05, remaining)):
                try:
                    chunk = os.read(key.fileobj.fileno(), 65536)
                except (BlockingIOError, OSError):
                    continue
                if not chunk:
                    try:
                        selector.unregister(key.fileobj)
                    except KeyError:
                        pass
                    continue
                if key.fileobj is proc.stdout:
                    stdout += chunk
                else:
                    stderr += chunk
                if len(stdout) > limit:
                    proc.kill()
                    proc.wait(timeout=2)
                    return "overflow", bytes(stdout[:limit]), bytes(stderr)
        proc.wait(timeout=2)
        return proc.returncode, bytes(stdout), bytes(stderr)
    finally:
        selector.close()
        for stream in (proc.stdout, proc.stderr):
            try:
                stream.close()
            except OSError:
                pass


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


def _record_metric(result, image_id, source, started):
    """Append one bounded operational health sample; never affect execution."""
    if not METRICS_FILE:
        return
    try:
        record = {
            "ts_ms": int(time.time() * 1000),
            "ok": bool(result.ok),
            "kind": result.kind or ("ok" if result.ok else "error"),
            "image": image_id or IMAGE_ID,
            "duration_ms": round((time.monotonic() - started) * 1000, 1),
            "cell_sha256": hashlib.sha256((source or "").encode("utf-8")).hexdigest(),
        }
        path = os.path.expanduser(METRICS_FILE)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, sort_keys=True) + "\n")
    except Exception:
        pass


def reattach_named_image(accept_state_loss=False):
    """Explicitly reattach the configured named image without replaying a cell.

    Returns ``(handle, info)``. When there is no previous handle in this kernel
    this is a first attach, not a state-loss claim. The canonical manager
    re-checks actor/context/imports/generation; the old source definitions are
    never sent again.
    """
    global NAMED_HANDLE, NAMED_MANAGER
    previous = NAMED_HANDLE
    if previous is None:
        handle = ensure_named_image()
        if handle is None:
            raise NamedImageError("this kernel is not configured for a named image")
        info = {
            "reattached": True,
            "same_epoch": None,
            "state_loss": False,
            "previous_epoch": None,
            "epoch": handle.epoch,
            "previous_generation": None,
            "generation": handle.generation,
            "replayed": False,
            "notice": (
                f"attached to image epoch {handle.epoch}; there was no previous "
                "handle in this kernel, so no state-loss claim is made and no "
                "cell was replayed"
            ),
        }
    else:
        handle, info = previous.manager.reattach(
            previous, accept_state_loss=accept_state_loss
        )
    NAMED_HANDLE = handle
    NAMED_MANAGER = handle.manager
    status = handle.status()
    data = dict(info)
    data.update({
        "image": handle.image_id,
        "name": handle.name,
        "status": status,
    })
    return handle, data


def execute_image(source, image_id=None, actor=None, socket=None, loamd=None,
                  allow_mutation=None, timeout=20, expected_generation=None):
    """Run one closed image-REPL cell through the existing loamd runtime.

    Every failure is returned as a typed ImageResult; this function never
    terminates or restarts the Jupyter kernel, and it never replays a cell.
    """
    started = time.monotonic()
    result = _execute_image(source, image_id, actor, socket, loamd,
                            allow_mutation, timeout, expected_generation)
    _record_metric(result, image_id, source, started)
    return result


def _execute_image(source, image_id=None, actor=None, socket=None, loamd=None,
                   allow_mutation=None, timeout=20, expected_generation=None):
    handle = ensure_named_image()
    image_id = image_id or (handle.image_id if handle else None) or IMAGE_ID
    actor = actor or ACTOR
    if not image_id or not actor:
        return _failure("configuration", "kernel is not bound to a Loam image/actor")
    if allow_mutation is None:
        allow_mutation = ALLOW_MUTATION
    if mutation_command(source) and not allow_mutation:
        return _failure(
            "mutation-denied",
            "mutation commands are disabled for this Jupyter image kernel",
        )
    status, stdout, stderr = _run_bounded(
        image_eval_argv(source, image_id, actor, socket, loamd, expected_generation),
        timeout, MAX_RESPONSE_BYTES,
    )
    if status == "timeout":
        return _failure(
            "timeout",
            f"image evaluation exceeded {timeout}s; the shared image was left "
            "untouched and the cell was not replayed. Interrupt or reattach explicitly.",
        )
    if status == "overflow":
        return _failure(
            "output-limit",
            f"image response exceeded the {MAX_RESPONSE_BYTES}-byte bridge limit; "
            "output was not delivered and the cell was not replayed.",
        )
    if status == "unavailable":
        return _classify_runtime_failure(127, stdout, stderr)
    # loamd may emit a structured JSON refusal and still exit non-zero; prefer
    # that typed refusal over a generic process-exit diagnostic.
    try:
        payload = json.loads(stdout.decode("utf-8", "replace")) if stdout else None
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        if not payload.get("ok"):
            return _classify_image_error(
                str(payload.get("error") or "image runtime refused the command")
            )
        data = payload.get("data")
        # The image REPL wraps a typed evaluation failure as an outer success.
        # Surface it as a cell error so the notebook does not present it as a
        # normal result, while keeping the live image attached.
        if isinstance(data, dict) and data.get("ok") is False and data.get("error"):
            return _classify_image_error(str(data.get("error")))
        return ImageResult(True, data=data)
    if status != 0:
        return _classify_runtime_failure(status, stdout, stderr)
    return _failure(
        "protocol",
        (stderr.decode("utf-8", "replace") or stdout.decode("utf-8", "replace"))
        or "image runtime returned no JSON",
    )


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
            reattach = REATTACH_RE.match(control)
            if control == "(loam/image detach)" and NAMED_HANDLE is not None:
                result = ImageResult(True, data=NAMED_HANDLE.detach())
                NAMED_HANDLE = None
            elif reattach:
                accept = reattach.group(1) in (":accept-state-loss", ":confirm-state-loss")
                active_handle, data = reattach_named_image(accept_state_loss=accept)
                result = ImageResult(True, data=data)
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
            kind = type(error).__name__.lower()
            if "stateloss" in kind:
                name = "LoamImageStateLoss"
            elif "stale" in kind:
                name = "LoamImageStale"
            else:
                name = "LoamImageError"
            return self._fail(name, str(error), silent)
        if not result.ok:
            if result.kind in {"runtime-lost", "runtime-exit"} and NAMED_HANDLE is not None:
                # The shared image/socket may be gone. Drop only this local
                # attachment; never replay the failed cell (it may have had
                # side effects before the transport died).
                NAMED_HANDLE.close()
                NAMED_HANDLE = None
            names = {
                "timeout": "LoamImageTimeout",
                "output-limit": "LoamImageOutputLimit",
                "runtime-lost": "LoamImageLost",
                "runtime-exit": "LoamImageLost",
                "protocol": "LoamImageProtocolError",
                "mutation-denied": "LoamImageDenied",
                "configuration": "LoamImageError",
            }
            name = names.get(result.kind)
            if name is None:
                denied = ("authorized" in (result.error or "").lower()
                          or "scope" in (result.error or "").lower())
                name = "LoamImageDenied" if denied else "LoamImageError"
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
