#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Jupyter bridge to the canonical Soil typed execution boundary.

The bridge does not evaluate or parse Soil. It starts the canonical DevEx
stdio server (tools/devex/main.soil) and sends one correlated
``(request ID execute SOURCE [STEPS])`` line per cell. The native server calls
``core/repl.soil`` -> ``try-load``; that single boundary handles the native
reader (multiline forms, strings, comments, multiple forms), nil, and typed
errors. Responses are ``(response ID ok repl-result)`` or
``(response ID error condition)``.

The provisional marker adapter remains in ``soil_kernel.py`` as a fallback.
"""
import os
import selectors
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass

try:
    from ipykernel.kernelbase import Kernel
except ImportError:  # pragma: no cover
    sys.stderr.write("ipykernel is required: pip install ipykernel\n")
    raise

ROOT = os.environ.get("SOIL_CANONICAL_ROOT", os.path.expanduser("~/work/jupyter-soil-501257e2"))
WASM = os.environ.get("SOIL_WASM", os.path.expanduser(
    "~/src/soil-rust-pilot/target/wasm32-wasip2/release/soil-wasm.wasm"))
WASMTIME = os.environ.get("SOIL_WASMTIME") or shutil.which("wasmtime") or os.path.expanduser(
    "~/.local/opt/wasmtime-v48/wasmtime")
TIMEOUT = float(os.environ.get("SOIL_JUPYTER_TIMEOUT", "60"))
STEPS = os.environ.get("SOIL_JUPYTER_STEPS")

MODULES = (
    "std/bindings/wasi-io.generated.soil",
    "std/bindings/wasi-cli.generated.soil",
    "std/wasi/stdio.soil",
    "core/repl.soil",
    "tools/lsp/protocol.soil",
    "tools/lsp/document.soil",
    "tools/lsp/analyze.soil",
    "tools/devex/presentation.soil",
    "tools/devex/condition.soil",
    "tools/devex/inspector.soil",
    "tools/devex/protocol.soil",
    "tools/devex/main.soil",
)


class CanonicalError(RuntimeError):
    pass


class CanonicalTimeout(CanonicalError):
    pass


class ProtocolError(CanonicalError):
    pass


@dataclass
class Execution:
    ok: bool
    text: str = None
    value: object = None
    kind: str = None
    message: str = None


class _Reader:
    def __init__(self, text):
        self.text = text
        self.index = 0

    def skip_space(self):
        while self.index < len(self.text):
            char = self.text[self.index]
            if char.isspace():
                self.index += 1
            elif char == ";":
                while self.index < len(self.text) and self.text[self.index] != "\n":
                    self.index += 1
            else:
                break

    def parse(self):
        self.skip_space()
        if self.index >= len(self.text):
            raise ProtocolError("empty response")
        char = self.text[self.index]
        if char == "(":
            return self.parse_list()
        if char == "'":
            self.index += 1
            return ["quote", self.parse()]
        if char == '"':
            return self.parse_string()
        start = self.index
        while self.index < len(self.text):
            char = self.text[self.index]
            if char.isspace() or char in "();'":
                break
            self.index += 1
        if start == self.index:
            raise ProtocolError("unexpected response character %r" % char)
        return self.text[start:self.index]

    def parse_list(self):
        self.index += 1
        values = []
        while True:
            self.skip_space()
            if self.index >= len(self.text):
                raise ProtocolError("unterminated response list")
            if self.text[self.index] == ")":
                self.index += 1
                return values
            values.append(self.parse())

    def parse_string(self):
        self.index += 1
        out = []
        while self.index < len(self.text):
            char = self.text[self.index]
            self.index += 1
            if char == '"':
                return "".join(out)
            if char != "\\":
                out.append(char)
                continue
            if self.index >= len(self.text):
                raise ProtocolError("unterminated response string escape")
            escaped = self.text[self.index]
            self.index += 1
            out.append({"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}.get(escaped, escaped))
        raise ProtocolError("unterminated response string")


def parse_sexp(text):
    reader = _Reader(text)
    return reader.parse()


def field(node, name):
    if not isinstance(node, list):
        return None
    for item in node:
        if isinstance(item, list) and len(item) >= 2 and item[0] == name:
            return item[1]
    return None


def soil_string_literal(text):
    """Encode a Python string as a Soil reader string literal.

    The native reader decodes these escapes. This is transport quoting only;
    the source is not parsed or interpreted here.
    """
    escaped = []
    for char in text:
        if char == "\\":
            escaped.append("\\\\")
        elif char == '"':
            escaped.append('\\"')
        elif char == "\n":
            escaped.append("\\n")
        elif char == "\r":
            escaped.append("\\r")
        elif char == "\t":
            escaped.append("\\t")
        else:
            escaped.append(char)
    return '"' + "".join(escaped) + '"'


def canonical_argv(root=None, wasm=None, wasmtime=None):
    root = root or ROOT
    wasm = wasm or WASM
    wasmtime = wasmtime or WASMTIME
    return [
        wasmtime, "run", "--dir", root, wasm,
        "--prelude", os.path.join(root, "core/prelude.soil"),
        "--call", "main",
    ] + [os.path.join(root, name) for name in MODULES]


class CanonicalRepl:
    """One canonical DevEx server process with correlated requests."""

    def __init__(self, argv=None, timeout=None, steps=None):
        self.argv = list(argv) if argv is not None else canonical_argv()
        self.timeout = TIMEOUT if timeout is None else timeout
        self.steps = STEPS if steps is None else steps
        self.root = ROOT
        self.proc = None
        self.selector = None
        self._out = b""
        self._err = b""
        self.next_id = 1

    def _start(self):
        if self.proc is not None and self.proc.poll() is None:
            return
        self.close()
        self.proc = subprocess.Popen(
            self.argv,
            cwd=self.root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        os.set_blocking(self.proc.stdout.fileno(), False)
        os.set_blocking(self.proc.stderr.fileno(), False)
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.proc.stdout, selectors.EVENT_READ)
        self.selector.register(self.proc.stderr, selectors.EVENT_READ)
        self._out = b""
        self._err = b""

    def close(self):
        proc = self.proc
        self.proc = None
        if self.selector is not None:
            self.selector.close()
            self.selector = None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1.0)
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass

    def restart(self):
        self.close()

    def interrupt(self):
        self.restart()

    def _drain(self):
        if self.proc is None:
            return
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

    def _read_line(self):
        deadline = time.monotonic() + self.timeout
        while b"\n" not in self._out:
            if self.proc is None:
                raise CanonicalError("canonical Soil server is not running")
            if self.proc.poll() is not None:
                self._drain()
                if b"\n" in self._out:
                    break
                message = self._err.decode("utf-8", "replace").strip()
                raise CanonicalError(message or "canonical Soil server exited")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.close()
                raise CanonicalTimeout("canonical Soil server did not answer within %gs" % self.timeout)
            events = self.selector.select(min(0.05, remaining))
            for key, _ in events:
                try:
                    chunk = os.read(key.fileobj.fileno(), 65536)
                except (BlockingIOError, OSError):
                    continue
                if not chunk:
                    try:
                        self.selector.unregister(key.fileobj)
                    except KeyError:
                        pass
                    continue
                if key.fileobj is self.proc.stdout:
                    self._out += chunk
                else:
                    self._err += chunk
        line, self._out = self._out.split(b"\n", 1)
        return line.decode("utf-8", "replace").rstrip("\r")

    def execute(self, source, steps=None):
        try:
            self._start()
        except OSError as error:
            raise CanonicalError("cannot start canonical Soil server: %s" % error) from error
        request_id = self.next_id
        self.next_id += 1
        limit = self.steps if steps is None else steps
        request = "(request %d execute %s" % (request_id, soil_string_literal(source))
        if limit not in (None, ""):
            request += " %s" % int(limit)
        request += ")\n"
        try:
            self.proc.stdin.write(request.encode("utf-8"))
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            self._drain()
            message = self._err.decode("utf-8", "replace").strip()
            self.close()
            raise CanonicalError(message or ("canonical stdin closed: %s" % error)) from error
        line = self._read_line()
        return self._parse_response(line, request_id)

    @staticmethod
    def _parse_response(line, request_id):
        message = parse_sexp(line)
        if not isinstance(message, list) or len(message) < 3 or message[0] != "response":
            raise ProtocolError("unexpected response: %s" % line)
        if str(message[1]) != str(request_id):
            raise ProtocolError("uncorrelated response id %s (wanted %s)" % (message[1], request_id))
        status = str(message[2])
        payload = message[3] if len(message) > 3 else None
        if status == "ok":
            text = field(payload, ":text")
            if not isinstance(text, str):
                value = field(payload, ":value")
                text = "nil" if value is None or value == "nil" else str(value)
            return Execution(True, text=text, value=field(payload, ":value"))
        if status == "error":
            kind = field(payload, ":kind")
            message = field(payload, ":message")
            return Execution(
                False,
                kind=str(kind) if kind is not None else "execution-error",
                message=str(message) if message is not None else line,
            )
        raise ProtocolError("unknown response status %r" % status)


class SoilCanonicalKernel(Kernel):
    implementation = "soil-canonical"
    implementation_version = "0.3.0"
    language = "soil"
    language_version = "0.1"
    language_info = {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil"}
    banner = "Soil (canonical typed execution boundary)"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.repl = CanonicalRepl()

    def do_execute(self, code, silent, store_history=True, user_expressions=None,
                   allow_stdin=False, **_):
        try:
            result = self.repl.execute(code)
        except CanonicalTimeout as error:
            self.repl.restart()
            return self._fail("SoilTimeout", str(error), silent)
        except ProtocolError as error:
            self.repl.restart()
            return self._fail("SoilProtocolError", str(error), silent)
        except CanonicalError as error:
            self.repl.restart()
            return self._fail("SoilReplError", str(error), silent)
        except Exception as error:  # keep the shell reply typed
            self.repl.restart()
            return self._fail(type(error).__name__, str(error), silent)

        if not result.ok:
            return self._fail(result.kind or "SoilError", result.message or "execution failed", silent)
        if not silent and result.text is not None:
            self.send_response(
                self.iopub_socket,
                "execute_result",
                {
                    "execution_count": self.execution_count,
                    "data": {"text/plain": result.text},
                    "metadata": {},
                },
            )
        return {"status": "ok", "execution_count": self.execution_count,
                "payload": [], "user_expressions": {}}

    def _fail(self, ename, evalue, silent):
        if not silent:
            self.send_response(
                self.iopub_socket,
                "error",
                {"ename": ename, "evalue": evalue, "traceback": [evalue]},
            )
        return {"status": "error", "execution_count": self.execution_count,
                "ename": ename, "evalue": evalue, "traceback": [evalue]}

    def do_is_complete(self, code):
        return {"status": "complete"}

    def do_interrupt(self):
        try:
            self.repl.interrupt()
        except Exception:
            pass
        return {"status": "ok"}

    def do_shutdown(self, restart):
        self.repl.close()
        return {"status": "ok", "restart": restart}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp

    IPKernelApp.launch_instance(kernel_class=SoilCanonicalKernel)
