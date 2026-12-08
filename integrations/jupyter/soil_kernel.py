#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Minimal optional Jupyter kernel adapter for the native Soil REPL.

It is an adapter, not an interpreter: every cell is sent as one line to the
existing `soil-repl` process and its printed result is returned. There is no
second runtime, no sandbox, and no parsing of Soil in Python.

Wire: soil-repl is used in --stdin-eval mode (one expression per line, one
printed value per line). If the REPL is not installed the kernel answers every
cell with a typed error instead of pretending to run.
"""
import json, os, shutil, subprocess, sys

try:
    from ipykernel.kernelbase import Kernel
except ImportError:  # pragma: no cover - import guard only
    sys.stderr.write("ipykernel is required: pip install ipykernel\n")
    raise

REPL = os.environ.get("SOIL_REPL", os.path.expanduser("~/.local/share/soil/bin/soil-repl"))
SOIL_ROOT = os.environ.get("SOIL_ROOT", os.path.expanduser("~/src/fungOS/soil"))
TIMEOUT = float(os.environ.get("SOIL_KERNEL_TIMEOUT", "30"))


class SoilKernel(Kernel):
    implementation = "soil"
    implementation_version = "0.1.0"
    language = "soil"
    language_version = "0.1"
    language_info = {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil"}
    banner = "Soil (native REPL adapter)"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.proc = None

    def _repl(self):
        if self.proc and self.proc.poll() is None:
            return self.proc
        if not os.path.exists(REPL):
            return None
        prelude = os.path.join(SOIL_ROOT, "crates/soil-lang/stdlib/prelude.soil")
        argv = [REPL]
        if os.path.exists(prelude):
            argv += ["--prelude", prelude]
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, bufsize=1)
        return self.proc

    def do_execute(self, code, silent, store_history=True, user_expressions=None,
                   allow_stdin=False, **_):
        proc = self._repl()
        if proc is None:
            return {"status": "error", "execution_count": self.execution_count,
                    "ename": "ReplUnavailable", "evalue": f"no Soil REPL at {REPL}",
                    "traceback": [f"no Soil REPL at {REPL}"]}
        out = []
        try:
            for line in [l for l in code.splitlines() if l.strip()]:
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
                reply = proc.stdout.readline()
                if reply == "":
                    raise RuntimeError("REPL closed the stream")
                out.append(reply.rstrip("\n"))
        except Exception as error:  # typed failure, never a silent empty result
            return {"status": "error", "execution_count": self.execution_count,
                    "ename": type(error).__name__, "evalue": str(error),
                    "traceback": [str(error)]}
        if not silent:
            self.send_response(self.iopub_socket, "stream",
                               {"name": "stdout", "text": "\n".join(out) + "\n"})
        return {"status": "ok", "execution_count": self.execution_count,
                "payload": [], "user_expressions": {}}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=SoilKernel)
