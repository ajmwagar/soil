#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Transport adapter for the existing canonical core/image JSON server.

The canonical loamd external-image path sends newline JSON to a `soil-image`
runtime. This adapter only starts the existing core/image + tools/image/main
server and forwards requests. It is not an evaluator: all Soil eval is performed
by the canonical image server.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.environ.get("SOIL_CANONICAL_ROOT", "/home/ajmwagar/work/jupyter-soil-501257e2")
WASM = os.environ.get("SOIL_WASM", "/home/ajmwagar/src/soil-rust-pilot/target/wasm32-wasip2/release/soil-wasm.wasm")
WASMTIME = os.environ.get("SOIL_WASMTIME", "/home/ajmwagar/.local/opt/wasmtime-v48/wasmtime")
MODULES = [
    "std/bindings/wasi-io.generated.soil",
    "std/bindings/wasi-cli.generated.soil",
    "std/wasi/stdio.soil",
    "std/wasi/fs.soil",
    "core/repl.soil",
    "tools/devex/audio.soil",
    "tools/devex/presentation.soil",
    "lib/presentation.soil",
    "tools/tend/digest.soil",
    "tools/tend/context.soil",
    "tend.context.soil",
    "core/image.soil",
    "tools/image/main.soil",
]

# Named-image lifecycle controls are host-side protocol translations. They do
# not evaluate Soil and they only use operations already defined by
# ``tools/image/main.soil``. The image server keeps the one live Store; this
# adapter never starts a second evaluator.
CONTROL = re.compile(
    r'^\s*\(loam/image\s+(checkpoint|restore|reload|status|load|detach|reset|fork)'
    r'(?:\s+"((?:[^"\\]|\\.)*)")?\s*\)\s*$'
)


def control_request(source, session):
    """Translate the small named-image control vocabulary to core/image ops."""
    match = CONTROL.match(source or "")
    if not match:
        return None
    op, raw_path = match.group(1), match.group(2)
    if op in {"detach", "reset", "fork"}:
        return {"ok": False, "error":
                f"loam/image {op} is not a core/image op; the named-image handle owns it"}
    request = {"op": op if op != "checkpoint" else "snapshot", "session": session}
    if raw_path is not None:
        request["path"] = bytes(raw_path, "utf-8").decode("unicode_escape")
    return request

def child():
    return subprocess.Popen(
        [WASMTIME, "run", "--dir", ".", "--dir", ROOT, WASM, "--prelude", os.path.join(ROOT, "core/prelude.soil"),
         "--call", "main"] + [os.path.join(ROOT, name) for name in MODULES],
        cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr,
        text=True, bufsize=1,
    )

def main():
    proc = child()
    session = "default"
    try:
        for line in sys.stdin:
            if not line.strip():
                continue
            request = json.loads(line)
            if request.get("op") == "start":
                request = {"op": "attach", "session": str(request.get("id") or session)}
            elif "session" not in request:
                request["session"] = session
            if request.get("op") == "eval":
                translated = control_request(str(request.get("source", "")), session)
                if translated is not None:
                    if translated.get("ok") is False:
                        print(json.dumps(translated), flush=True)
                        continue
                    request = translated
            session = str(request.get("session") or session)
            proc.stdin.write(json.dumps(request) + "\n")
            proc.stdin.flush()
            response = proc.stdout.readline()
            if not response:
                print(json.dumps({"ok": False, "error": "core/image exited"}), flush=True)
                return 1
            print(response.strip(), flush=True)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
