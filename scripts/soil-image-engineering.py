#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Transport adapter for the persistent Soil engineering Loam command.

This is Jupyter/loamd transport only. Soil evaluation and provider calls happen
inside `loam run soil-engineering`; this adapter never evaluates Soil and never
calls the engineering provider itself.
"""
import json
import os
import subprocess
import sys

ROOT = os.environ.get("ENGINEERING_ROOT", "/home/ajmwagar/work/journals-transmog-provider-1213")
COMMAND_ROOT = os.environ.get("ENGINEERING_COMMAND_ROOT", os.path.join(ROOT, ".scratch/engineering-provider/commands"))
SPORE_ROOT = os.environ.get("ENGINEERING_SPORE_ROOT", os.path.join(ROOT, ".scratch/engineering-provider/spores"))
LOAM = os.environ.get("ENGINEERING_LOAM", "/usr/local/bin/loam")


def child():
    argv = [LOAM, "run", "--root", COMMAND_ROOT, "--root", SPORE_ROOT, "soil-engineering"]
    return subprocess.Popen(
        argv, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=sys.stderr, text=True, bufsize=1,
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
            session = str(request.get("session") or session)
            proc.stdin.write(json.dumps(request) + "\n")
            proc.stdin.flush()
            response = proc.stdout.readline()
            if not response:
                print(json.dumps({"ok": False, "error": "soil-engineering command exited"}), flush=True)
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
