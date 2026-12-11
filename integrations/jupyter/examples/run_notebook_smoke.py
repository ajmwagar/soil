#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Run a versioned Soil example notebook through a real Jupyter kernel.

This is a test runner, not an evaluator. It starts one kernel with
jupyter_client and compares actual execute_result MIME/text against the
manifest. No output is synthesized.
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path


def run_cell(kc, code, timeout):
    msg_id = kc.execute(code)
    reply = kc.get_shell_msg(timeout=timeout)
    data, errors = [], []
    while True:
        msg = kc.get_iopub_msg(timeout=timeout)
        if msg.get("parent_header", {}).get("msg_id") != msg_id:
            continue
        if msg["msg_type"] == "execute_result":
            data.append(msg["content"]["data"])
        if msg["msg_type"] == "error":
            errors.append(msg["content"].get("evalue", ""))
        if msg["msg_type"] == "status" and msg["content"].get("execution_state") == "idle":
            break
    return reply["content"]["status"], data, errors


def check(expected, status, data, errors):
    failures = []
    if status != expected.get("status", "ok"):
        failures.append("status %r != %r" % (status, expected.get("status", "ok")))
    if errors and expected.get("status", "ok") == "ok":
        failures.append("unexpected errors: %r" % errors)
    payload = data[-1] if data else {}
    for mime in expected.get("mime", []):
        if mime not in payload:
            failures.append("missing MIME %s" % mime)
    if "text_plain" in expected and payload.get("text/plain") != expected["text_plain"]:
        failures.append("text/plain %r != %r" % (payload.get("text/plain"), expected["text_plain"]))
    for needle in expected.get("text_contains", []):
        if needle not in str(payload.get("text/plain", "")):
            failures.append("text/plain missing %r" % needle)
    for needle in expected.get("html_contains", []):
        if needle not in str(payload.get("text/html", "")):
            failures.append("text/html missing %r" % needle)
    if "json" in expected:
        actual = payload.get("application/json", {})
        if not isinstance(actual, dict):
            failures.append("application/json is not an object")
        else:
            for key, value in expected["json"].items():
                if actual.get(key) != value:
                    failures.append("json[%s] %r != %r" % (key, actual.get(key), value))
    if "json_message_contains" in expected:
        message = str(payload.get("application/json", {}).get("message", ""))
        if expected["json_message_contains"] not in message:
            failures.append("json message missing %r" % expected["json_message_contains"])
    return failures, payload


def main():
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notebook", default=str(here / "soil-core-v1.ipynb"))
    parser.add_argument("--manifest", default=str(here / "manifest.json"))
    parser.add_argument("--kernel-name", default="soil")
    parser.add_argument("--jupyter-path", default=None)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--clean-env", action="store_true")
    args = parser.parse_args()
    manifest = json.loads(Path(args.manifest).read_text())
    notebook = json.loads(Path(args.notebook).read_text())
    if args.jupyter_path:
        os.environ["JUPYTER_PATH"] = args.jupyter_path
    from jupyter_client import KernelManager
    home = tempfile.mkdtemp(prefix="soil-notebook-home-")
    cwd = tempfile.mkdtemp(prefix="soil-notebook-cwd-")
    env = os.environ.copy()
    if args.clean_env:
        env = {"PATH": "/usr/bin:/bin", "HOME": home}
        if args.jupyter_path:
            env["JUPYTER_PATH"] = args.jupyter_path
    km = KernelManager(kernel_name=args.kernel_name)
    km.start_kernel(cwd=cwd, env=env)
    kc = km.client()
    kc.start_channels()
    summary = []
    failures = []
    try:
        kc.wait_for_ready(timeout=args.timeout)
        for index, cell in enumerate(notebook["cells"]):
            if cell.get("cell_type") != "code":
                continue
            key = str(index)
            expected = manifest.get("expected", {}).get(key)
            if expected is None:
                failures.append("cell %s has no expected result" % key)
                continue
            status, data, errors = run_cell(kc, "".join(cell.get("source", [])), args.timeout)
            cell_failures, payload = check(expected, status, data, errors)
            summary.append({"cell": index, "status": status,
                            "mime": sorted(payload.keys()),
                            "failures": cell_failures})
            failures.extend("cell %s: %s" % (key, failure) for failure in cell_failures)
    finally:
        try:
            kc.stop_channels()
        finally:
            km.shutdown_kernel(now=True)
    print(json.dumps({
        "ok": not failures,
        "version": manifest.get("version"),
        "notebook": args.notebook,
        "kernel": args.kernel_name,
        "checks": summary,
        "failures": failures,
    }, indent=2, sort_keys=True))
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
