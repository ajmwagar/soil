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
import base64
import hashlib
import html
import json
import os
import re
import selectors
import shutil
import subprocess
import sys
import tempfile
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
VFS_ROOT = os.environ.get("SOIL_JUPYTER_VFS_ROOT", os.path.expanduser("~/.local/share/theseus/vfs"))
VFS_BIN = os.environ.get("SOIL_JUPYTER_VFS_BIN") or shutil.which("fungos-vfs") or os.path.expanduser(
    "~/.local/bin/fungos-vfs")
ASSET = os.environ.get("SOIL_JUPYTER_ASSET")
TEND_CONTEXT = os.environ.get("TEND_CONTEXT", "").strip()
TEND_WORKSPACE = os.path.expanduser(os.environ.get("TEND_WORKSPACE", "").strip())

MODULES = (
    "std/bindings/wasi-io.generated.soil",
    "std/bindings/wasi-cli.generated.soil",
    "std/wasi/stdio.soil",
    "std/wasi/fs.soil",
    "core/repl.soil",
    "tools/devex/audio.soil",
    "tools/lsp/protocol.soil",
    "tools/lsp/document.soil",
    "tools/lsp/analyze.soil",
    "tools/devex/presentation.soil",
    "lib/presentation.soil",
    "tools/devex/condition.soil",
    "tools/devex/inspector.soil",
    "tools/devex/protocol.soil",
    "tools/devex/main.soil",
    "tools/tend/digest.soil",
    "tools/tend/context.soil",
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
    presentation: object = None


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


def canonical_argv(root=None, wasm=None, wasmtime=None, workspace=None,
                   context=None):
    root = root or ROOT
    wasm = wasm or WASM
    wasmtime = wasmtime or WASMTIME
    workspace = workspace or TEND_WORKSPACE or root
    context = TEND_CONTEXT if context is None else context
    argv = [wasmtime, "run", "--dir", "."]
    if os.path.realpath(workspace) != os.path.realpath(root):
        argv += ["--dir", os.path.realpath(root)]
    argv += [
        wasm,
        "--prelude", os.path.join(root, "core/prelude.soil"),
        "--call", "main",
    ]
    modules = [os.path.join(root, name) for name in MODULES]
    return argv + modules


class CanonicalRepl:
    """One canonical DevEx server process with correlated requests."""

    def __init__(self, argv=None, timeout=None, steps=None):
        self.argv = list(argv) if argv is not None else canonical_argv()
        self.timeout = TIMEOUT if timeout is None else timeout
        self.steps = STEPS if steps is None else steps
        self.root = ROOT
        self.workspace = TEND_WORKSPACE or ROOT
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
            cwd=self.workspace,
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
            presentation = field(payload, ":presentation")
            if presentation == "nil":
                presentation = None
            return Execution(True, text=text, value=field(payload, ":value"),
                             presentation=presentation)
        if status == "error":
            kind = field(payload, ":kind")
            message = field(payload, ":message")
            return Execution(
                False,
                kind=str(kind) if kind is not None else "execution-error",
                message=str(message) if message is not None else line,
            )
        raise ProtocolError("unknown response status %r" % status)


def _text(value):
    if value is None:
        return "nil"
    if isinstance(value, str):
        return value
    return str(value)


def _safe_svg(svg):
    if not isinstance(svg, str) or len(svg) > 1048576:
        return False
    lowered = svg.lower()
    forbidden = ("<script", "<foreignobject", "<iframe", "<object", "<embed",
                 "javascript:", "data:", "xlink:href", "href=")
    if any(word in lowered for word in forbidden):
        return False
    if re.search(r"\son[a-z]+\s*=", lowered):
        return False
    return lowered.lstrip().startswith("<svg")


def _safe_vfs_path(path):
    return (isinstance(path, str)
            and 0 < len(path) <= 512
            and not path.startswith("/")
            and ".." not in path
            and "\\" not in path
            and "://" not in path
            and not any(ord(ch) < 32 for ch in path))


def _sniff_mime(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data.lstrip().startswith(b"<svg"):
        return "image/svg+xml"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")):
        try:
            json.loads(text)
            return "application/json"
        except ValueError:
            pass
    return "text/plain"


def _read_vfs(path):
    if not _safe_vfs_path(path) or not os.access(VFS_BIN, os.X_OK):
        raise CanonicalError("VFS artifact path or fungos-vfs is unavailable")
    handle, temporary = tempfile.mkstemp(prefix="soil-jupyter-vfs-")
    os.close(handle)
    try:
        result = subprocess.run(
            [VFS_BIN, "--root", VFS_ROOT, "get", path, "--output", temporary],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15,
        )
        if result.returncode != 0:
            raise CanonicalError(result.stderr.decode("utf-8", "replace").strip() or "VFS get failed")
        with open(temporary, "rb") as stream:
            return stream.read()
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _read_asset(descriptor):
    path = field(descriptor, ":path")
    if path is not None:
        return _read_vfs(_text(path))
    if not ASSET:
        raise CanonicalError("no SOIL_JUPYTER_ASSET or VFS path for rich artifact")
    with open(ASSET, "rb") as stream:
        return stream.read()


def _wav_data(raw, data, sample_rate=None, channels=None, bits=None):
    """Validate a bounded PCM WAV and add standard MIME plus safe controls."""
    if not (44 <= len(raw) <= 8 * 1024 * 1024):
        raise CanonicalError("WAV payload is not bounded")
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE" or raw[12:16] != b"fmt ":
        raise CanonicalError("WAV magic is invalid")
    if int.from_bytes(raw[20:22], "little") != 1:
        raise CanonicalError("WAV is not PCM")
    rate = int.from_bytes(raw[24:28], "little")
    channel_count = int.from_bytes(raw[22:24], "little")
    bit_count = int.from_bytes(raw[34:36], "little")
    data_size = int.from_bytes(raw[40:44], "little")
    if data_size > len(raw) - 44:
        raise CanonicalError("WAV data size is invalid")
    if sample_rate is not None and rate != int(sample_rate):
        raise CanonicalError("WAV sample rate mismatch")
    if channels is not None and channel_count != int(channels):
        raise CanonicalError("WAV channel count mismatch")
    if bits is not None and bit_count != int(bits):
        raise CanonicalError("WAV sample width mismatch")
    encoded = base64.b64encode(raw).decode("ascii")
    data["audio/wav"] = encoded
    data["text/html"] = (
        '<audio controls preload="metadata" src="data:audio/wav;base64,'
        + encoded + '"></audio>'
    )


def _artifact_data(descriptor, data):
    asset = field(descriptor, ":asset")
    if not isinstance(asset, list):
        raise CanonicalError("rich artifact has no asset")
    sha = _text(field(asset, ":sha256"))
    media_type = _text(field(asset, ":media_type"))
    length = field(asset, ":byte_length")
    try:
        length = int(length)
    except (TypeError, ValueError):
        raise CanonicalError("rich artifact byte length is invalid")
    raw = _read_asset(descriptor)
    if len(raw) != length:
        raise CanonicalError("rich artifact length mismatch")
    if hashlib.sha256(raw).hexdigest() != sha:
        raise CanonicalError("rich artifact digest mismatch")
    sniffed = _sniff_mime(raw)
    if sniffed != media_type:
        raise CanonicalError("rich artifact MIME mismatch")
    if media_type == "audio/wav":
        _wav_data(raw, data)
    elif media_type in ("image/png", "image/jpeg", "image/gif", "image/webp"):
        data[media_type] = base64.b64encode(raw).decode("ascii")
    elif media_type == "image/svg+xml":
        svg = raw.decode("utf-8", "replace")
        if not _safe_svg(svg):
            raise CanonicalError("rich SVG artifact is unsafe")
        data[media_type] = svg
    elif media_type == "application/json":
        data[media_type] = json.loads(raw.decode("utf-8"))
    elif media_type == "text/plain":
        data[media_type] = raw.decode("utf-8", "replace")
    else:
        raise CanonicalError("rich artifact MIME is not safe")


def rich_data(execution):
    """Map the canonical repl-result presentation to Jupyter MIME bundles.

    The canonical server validates the descriptor; this host adapter only
    verifies the asset it is about to render and fails closed to text/plain.
    """
    data = {"text/plain": execution.text if execution.text is not None else "nil"}
    descriptor = execution.presentation
    if not isinstance(descriptor, list):
        return data
    kind = field(descriptor, ":kind")
    if kind == "json":
        try:
            data["application/json"] = json.loads(_text(field(descriptor, ":json")))
        except (TypeError, ValueError):
            pass
    elif kind == "table":
        headers = field(descriptor, ":headers") or []
        rows = field(descriptor, ":rows") or []
        head = "".join("<th>%s</th>" % html.escape(_text(cell)) for cell in headers)
        body = "".join(
            "<tr>%s</tr>" % "".join("<td>%s</td>" % html.escape(_text(cell)) for cell in row)
            for row in rows if isinstance(row, list)
        )
        data["text/html"] = "<table class=\"soil-table\"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (head, body)
    elif kind == "svg":
        svg = field(descriptor, ":svg")
        if _safe_svg(svg):
            data["image/svg+xml"] = svg
    elif kind == "audio":
        try:
            raw = base64.b64decode(_text(field(descriptor, ":base64")), validate=True)
            _wav_data(
                raw, data,
                field(descriptor, ":sample_rate"),
                field(descriptor, ":channels"),
                field(descriptor, ":bits"),
            )
        except Exception:
            pass
    elif kind in ("image", "artifact"):
        try:
            _artifact_data(descriptor, data)
        except Exception:
            pass
    return data


class SoilCanonicalKernel(Kernel):
    implementation = "soil-canonical"
    implementation_version = "0.4.0"
    language = "soil"
    language_version = "0.1"
    language_info = {
        "name": "soil",
        "mimetype": "text/x-soil",
        "file_extension": ".soil",
        # JupyterLab 4 resolves codemirror_mode through its CodeMirror 6
        # language registry. "Common Lisp" is a built-in Lisp mode, so this is
        # a metadata-only first increment: comments, strings, numbers,
        # def*/cond/let/if/defmacro keywords, symbols, and delimiters get native
        # Lisp highlighting without a Python-side Soil parser or a new runtime.
        "codemirror_mode": {
            "name": "Common Lisp",
            "mime": "text/x-common-lisp",
        },
    }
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
            try:
                data = rich_data(result)
            except Exception:
                data = {"text/plain": result.text}
            self.send_response(
                self.iopub_socket,
                "execute_result",
                {
                    "execution_count": self.execution_count,
                    "data": data,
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
