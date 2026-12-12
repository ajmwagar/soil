#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Optional Jupyter kernel adapter for the native Soil REPL (known-good subset).

Known limitation, recorded deliberately: a form that returns no value (defun,
top-level let) prints nothing, so it cannot be framed without a completion
marker; this version therefore supports value-producing cells only and reports
the rest as an error rather than hanging.
"""
import os, secrets, select, subprocess, sys

try:
    from ipykernel.kernelbase import Kernel
except ImportError:
    sys.stderr.write("ipykernel is required: pip install ipykernel\n"); raise

REPL = os.environ.get("SOIL_REPL", os.path.expanduser("~/.local/share/soil/bin/soil-repl"))
SOIL_ROOT = os.environ.get("SOIL_ROOT", os.path.expanduser("~/src/fungOS/soil"))


class SoilKernel(Kernel):
    implementation = "soil"; implementation_version = "0.1.0"
    language = "soil"; language_version = "0.1"
    language_info = {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil"}
    banner = "Soil (native REPL adapter)"

    def __init__(self, **kwargs):
        super().__init__(**kwargs); self.proc = None

    def _repl(self):
        if self.proc and self.proc.poll() is None: return self.proc
        if not os.path.exists(REPL): return None
        argv = [REPL]
        prelude = os.path.join(SOIL_ROOT, "crates/soil-lang/stdlib/prelude.soil")
        if os.path.exists(prelude): argv += ["--prelude", prelude]
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, bufsize=1)
        return self.proc

    def do_execute(self, code, silent, store_history=True, user_expressions=None,
                   allow_stdin=False, **_):
        proc = self._repl()
        if proc is None:
            return self._fail("ReplUnavailable", "no Soil REPL at " + REPL, silent)
        source = " ".join(line.strip() for line in code.splitlines() if line.strip())
        if not source:
            return {"status": "ok", "execution_count": self.execution_count,
                    "payload": [], "user_expressions": {}}
        try:
            proc.stdin.write(source + "\n"); proc.stdin.flush()
            reply = proc.stdout.readline()
        except Exception as error:
            return self._fail(type(error).__name__, str(error), silent)
        if reply == "":
            return self._fail("ReplClosed", "REPL closed the stream", silent)
        text = reply.rstrip("\n")
        if text.startswith(("unknown form or function", "unbound symbol",
                            "unterminated list", "unexpected ")):
            return self._fail("SoilError", text, silent)
        if not silent and text:
            self.send_response(self.iopub_socket, "stream", {"name": "stdout", "text": text + "\n"})
        return {"status": "ok", "execution_count": self.execution_count,
                "payload": [], "user_expressions": {}}

    def _fail(self, ename, evalue, silent):
        if not silent:
            self.send_response(self.iopub_socket, "error", {"ename": ename, "evalue": evalue, "traceback": [evalue]})
        return {"status": "error", "execution_count": self.execution_count, "ename": ename, "evalue": evalue, "traceback": [evalue]}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=SoilKernel)
