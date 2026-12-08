# SPDX-License-Identifier: MIT OR Apache-2.0
"""Persistent native Soil REPL process used by the Jupyter kernel.

One child process is started per kernel. Every cell is sent to that process;
there is no Python-side Soil evaluator and no second REPL.
"""

from __future__ import annotations

import os
import re
import selectors
import shlex
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .sexp import SexprError, field, normalize_source, parse_one, split_forms


class SoilReplError(RuntimeError):
    """The REPL could not be started, or it failed while evaluating a cell."""


class SoilTimeout(SoilReplError):
    """A cell exceeded the configured wall-clock bound."""


@dataclass
class Presentation:
    sha256: str
    media_type: str
    byte_length: int
    width: int
    height: int
    alt: str
    text: str


@dataclass
class Execution:
    text: str | None
    presentation: Presentation | None
    stderr: str


DEFAULT_TIMEOUT = 30.0
PRELOAD_ENV = "SOIL_JUPYTER_PRELOAD"
REPL_ENV = "SOIL_JUPYTER_REPL"
ASSET_ENV = "SOIL_JUPYTER_ASSET"
WELCOME = "Soil REPL. :help for commands."


def default_argv() -> list[str]:
    command = os.environ.get(REPL_ENV)
    if command:
        return shlex.split(command)
    return [os.environ.get("SOIL", "soil"), "repl"]


class SoilRepl:
    def __init__(self, argv: list[str] | None = None, timeout: float = DEFAULT_TIMEOUT):
        self.argv = argv or default_argv()
        self.timeout = timeout
        self.proc: subprocess.Popen[bytes] | None = None
        self._out = b""
        self._err = b""
        self._selector: selectors.BaseSelector | None = None

    # -- lifecycle -----------------------------------------------------
    def start(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        self.close()
        self.proc = subprocess.Popen(
            self.argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        assert self.proc.stdin is not None
        assert self.proc.stdout is not None
        assert self.proc.stderr is not None
        os.set_blocking(self.proc.stdin.fileno(), True)
        os.set_blocking(self.proc.stdout.fileno(), False)
        os.set_blocking(self.proc.stderr.fileno(), False)
        self._selector = selectors.DefaultSelector()
        self._selector.register(self.proc.stdout, selectors.EVENT_READ)
        self._selector.register(self.proc.stderr, selectors.EVENT_READ)
        self._out = b""
        self._err = b""
        self._read_until(lambda out, err: out.endswith(b"> "), self.timeout)
        self._out = b""
        self._err = b""
        self._preload()

    def _preload(self) -> None:
        spec = os.environ.get(PRELOAD_ENV, "")
        if not spec:
            return
        for item in spec.split(os.pathsep):
            if not item:
                continue
            path = Path(item)
            source = path.read_text(encoding="utf-8")
            for form in split_forms(source):
                self._run_line(normalize_source(form))

    def close(self) -> None:
        proc = self.proc
        self.proc = None
        if self._selector is not None:
            self._selector.close()
            self._selector = None
        if proc is None:
            return
        if proc.poll() is None:
            try:
                if proc.stdin is not None:
                    proc.stdin.write(b":quit\n")
                    proc.stdin.flush()
                proc.wait(timeout=1.0)
            except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
                proc.terminate()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.0)

    def restart(self) -> None:
        self.close()
        self.start()

    def interrupt(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            proc.terminate()
        self.close()

    # -- execution -----------------------------------------------------
    def execute(self, source: str) -> Execution:
        try:
            normalized = normalize_source(source)
        except SexprError:
            if not source.strip():
                return Execution(text=None, presentation=None, stderr="")
            raise
        self.start()
        try:
            return self._run_line(normalized)
        except (SoilReplError, SexprError):
            self.close()
            raise
        except Exception:
            self.close()
            raise

    def _run_line(self, source: str) -> Execution:
        if not source:
            raise SoilReplError("empty cell")
        marker = f"__SOIL_JUPYTER_DONE_{uuid.uuid4().hex}__"
        payload = f"{source}\n\"{marker}\"\n".encode("utf-8")
        assert self.proc is not None and self.proc.stdin is not None
        try:
            self.proc.stdin.write(payload)
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise SoilReplError(f"REPL stdin closed: {error}") from error
        raw, err = self._read_until(
            lambda out, err: re.search(
                re.escape(marker.encode()) + rb"\r?\n> ", out
            )
            is not None,
            self.timeout,
        )
        self._out = b""
        self._err = b""
        text, presentation = self._parse_result(raw, marker)
        return Execution(text=text, presentation=presentation, stderr=err.decode("utf-8", "replace"))

    def _parse_result(self, raw: bytes, marker: str) -> tuple[str | None, Presentation | None]:
        decoded = raw.decode("utf-8", "replace").replace("\r\n", "\n")
        index = decoded.rfind(marker)
        if index < 0:
            raise SoilReplError("REPL did not return its completion marker")
        before = decoded[:index]
        lines: list[str] = []
        for line in before.split("\n"):
            if line.startswith("> ") or line.startswith("... "):
                line = line[2:]
            if line == WELCOME:
                continue
            lines.append(line)
        while lines and lines[-1] == "":
            lines.pop()
        presentation = None
        for position, line in enumerate(lines):
            if not line.startswith("((:type repl-result)"):
                continue
            try:
                node = parse_one(line)
            except SexprError:
                continue
            kind = field(node, "type")
            if str(kind) != "repl-result":
                continue
            descriptor = field(node, "presentation")
            parsed = self._presentation(descriptor, field(node, "text"))
            if parsed is not None:
                presentation = parsed
                fallback = field(node, "text")
                text = str(fallback) if isinstance(fallback, str) else "\n".join(lines[:position])
                return text, presentation
        text = "\n".join(lines)
        return (text if text else None), presentation

    @staticmethod
    def _presentation(descriptor: object, fallback: object) -> Presentation | None:
        if not isinstance(descriptor, list):
            return None
        asset = field(descriptor, "asset")
        if not isinstance(asset, list):
            return None
        sha = field(asset, "sha256")
        media_type = field(asset, "media_type")
        byte_length = field(asset, "byte_length")
        width = field(descriptor, "width")
        height = field(descriptor, "height")
        alt = field(descriptor, "alt")
        if not all(isinstance(value, (str, int)) for value in (sha, media_type, byte_length, width, height)):
            return None
        if not isinstance(sha, str) or not isinstance(media_type, str):
            return None
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            return None
        if media_type not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
            return None
        if not isinstance(byte_length, int) or not 1 <= byte_length <= 8 * 1024 * 1024:
            return None
        if not isinstance(width, int) or not isinstance(height, int):
            return None
        if not (1 <= width <= 8192 and 1 <= height <= 8192):
            return None
        text = str(fallback) if isinstance(fallback, str) else ""
        return Presentation(
            sha256=sha,
            media_type=media_type,
            byte_length=byte_length,
            width=width,
            height=height,
            alt=str(alt) if isinstance(alt, str) else "",
            text=text,
        )

    # -- framing -------------------------------------------------------
    def _read_until(self, predicate, timeout: float) -> tuple[bytes, bytes]:
        assert self.proc is not None
        assert self._selector is not None
        deadline = time.monotonic() + timeout
        while True:
            if predicate(self._out, self._err):
                return self._out, self._err
            if self.proc.poll() is not None:
                self._drain()
                if predicate(self._out, self._err):
                    return self._out, self._err
                message = self._err.decode("utf-8", "replace").strip()
                if not message:
                    message = self._out.decode("utf-8", "replace").strip()
                raise SoilReplError(message or "Soil REPL exited")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.close()
                raise SoilTimeout(f"Soil REPL did not finish within {timeout:g}s")
            events = self._selector.select(min(0.1, remaining))
            for key, _ in events:
                try:
                    chunk = os.read(key.fileobj.fileno(), 65536)
                except BlockingIOError:
                    continue
                if key.fileobj is self.proc.stdout:
                    self._out += chunk
                else:
                    self._err += chunk
                if not chunk:
                    try:
                        self._selector.unregister(key.fileobj)
                    except KeyError:
                        pass

    def _drain(self) -> None:
        assert self.proc is not None
        for stream, name in ((self.proc.stdout, "out"), (self.proc.stderr, "err")):
            if stream is None:
                continue
            try:
                while True:
                    chunk = os.read(stream.fileno(), 65536)
                    if not chunk:
                        break
                    if name == "out":
                        self._out += chunk
                    else:
                        self._err += chunk
            except (BlockingIOError, OSError):
                pass
