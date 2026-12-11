#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Fresh-install smoke test for the portable Soil kernel.

Run with the target Python (the one named in kernel.json) after installing the
artifact into a temporary JUPYTER_PATH. The test supplies a minimal kernel
environment and asserts the bundled canonical source/wasm/wasmtime are enough:
text, table, SVG plot, and inline WAV audio.
"""
import argparse
import base64
import json
import os
import tempfile

from jupyter_client import KernelManager


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--jupyter-path", required=True)
    parser.add_argument("--kernel-name", default="soil")
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()
    os.environ["JUPYTER_PATH"] = args.jupyter_path
    home = tempfile.mkdtemp(prefix="soil-portable-home-")
    cwd = tempfile.mkdtemp(prefix="soil-portable-cwd-")
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": home,
        "JUPYTER_PATH": args.jupyter_path,
    }
    km = KernelManager(kernel_name=args.kernel_name)
    km.start_kernel(cwd=cwd, env=env)
    kc = km.client()
    kc.start_channels()
    summary = {}
    try:
        kc.wait_for_ready(timeout=args.timeout)

        def run(code):
            msg_id = kc.execute(code)
            reply = kc.get_shell_msg(timeout=args.timeout)
            data, errors = [], []
            while True:
                msg = kc.get_iopub_msg(timeout=args.timeout)
                if msg.get("parent_header", {}).get("msg_id") != msg_id:
                    continue
                if msg["msg_type"] == "execute_result":
                    data.append(msg["content"]["data"])
                if msg["msg_type"] == "error":
                    errors.append(msg["content"]["evalue"])
                if msg["msg_type"] == "status" and msg["content"].get("execution_state") == "idle":
                    break
            if reply["content"]["status"] != "ok":
                raise AssertionError("cell failed: %s %s" % (code, errors))
            return data

        data = run("(+ 1 2)")
        assert data[-1]["text/plain"] == "3", data
        summary["text"] = "ok"

        data = run('(presentation/table-result (quote table) "x y\\n1 2" '
                   '(list "x" "y") (list (list "1" "2")) '
                   '(presentation/inspect-ref "portable" 1 "inspect:1:0"))')
        assert "text/html" in data[-1] and "<table" in data[-1]["text/html"], data
        summary["table"] = "ok"

        data = run('(presentation/svg-result (quote svg) '
                   '"<svg xmlns=\\"http://www.w3.org/2000/svg\\" width=\\"80\\" height=\\"20\\">'
                   '<rect width=\\"80\\" height=\\"20\\"/></svg>" '
                   '(presentation/inspect-ref "portable" 1 "inspect:1:0"))')
        assert "image/svg+xml" in data[-1], data
        summary["svg"] = "ok"

        data = run('(presentation/audio-result (quote audio) '
                   '(audio/wav-base64 8000 440 40 12000) 8000 1 16 320 '
                   '(presentation/inspect-ref "portable" 1 "inspect:1:0"))')
        audio = data[-1]
        raw = base64.b64decode(audio["audio/wav"])
        assert raw[:4] == b"RIFF" and raw[8:12] == b"WAVE", raw[:12]
        assert "<audio controls" in audio["text/html"], audio["text/html"][:120]
        summary["audio"] = {"bytes": len(raw), "mime": "audio/wav", "controls": True}

        print(json.dumps({"ok": True, "kernel": args.kernel_name, "checks": summary}, indent=2, sort_keys=True))
    finally:
        try:
            kc.stop_channels()
        finally:
            km.shutdown_kernel(now=True)


if __name__ == "__main__":
    main()
