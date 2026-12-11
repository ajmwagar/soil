#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Journal bridge to the installed bounded SymEngine plugin.

Soil cells are executed by the canonical kernel. A small, explicit ``math/*``
control vocabulary calls the same installed Loam command that the REPL uses;
there is no Python symbolic engine and no second runtime. The command resolves
``fpl:symbolic/math@0.1.0`` through Loam's native-sidecar plugin linker.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from canonical_kernel import SoilCanonicalKernel, parse_sexp

try:
    from mu_present import MU_RENDERER_VERSION, MuPresent
except ImportError:  # pragma: no cover
    MU_RENDERER_VERSION, MuPresent = None, None

LOAM = os.environ.get("SYMBOLIC_LOAM", "/home/ajmwagar/.local/bin/loam")
COMMAND_ROOT = os.environ.get(
    "SYMBOLIC_COMMAND_ROOT",
    "/home/ajmwagar/work/journals-reattach-symbolic-1211/.scratch/symengine/commands",
)
SPORE_ROOT = os.environ.get(
    "SYMBOLIC_SPORE_ROOT",
    "/home/ajmwagar/work/journals-reattach-symbolic-1211/.scratch/symengine/spores",
)
TIMEOUT = float(os.environ.get("SYMBOLIC_TIMEOUT", "20"))
HEADERS = {
    "math/derivative": "derivative",
    "math/simplify": "simplify",
    "math/substitute": "substitute",
    "math/evaluate": "evaluate",
    "math/sample": "sample",
    "math/plot": "plot",
}


def command(operation: str, *args: object) -> dict:
    """Run one bounded operation through the installed Loam command."""
    argv = [LOAM, "run", "--root", COMMAND_ROOT, "--root", SPORE_ROOT,
            "symbolic", operation, *[str(value) for value in args]]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout"}
    except OSError as error:
        return {"ok": False, "error": "unavailable: " + str(error)}
    text = (result.stdout or "").strip()
    try:
        value = json.loads(text)
    except ValueError:
        detail = (result.stderr or text or "").strip()
        return {"ok": False, "error": detail or "no JSON from symbolic command"}
    if not isinstance(value, dict):
        return {"ok": False, "error": "symbolic command returned a non-object"}
    return value


def _points(samples: list[dict]) -> list[list[float]]:
    return [[float(item["x"]), float(item["y"])] for item in samples]


def plot_spec(expression: str, variable: str, start: float, end: float, count: int) -> dict:
    derived = command("derivative", expression, variable)
    if not derived.get("ok"):
        raise ValueError(str(derived.get("error") or "derivative failed"))
    derivative = str(derived.get("expression") or "")
    left = command("sample", expression, variable, start, end, count)
    right = command("sample", derivative, variable, start, end, count)
    if not left.get("ok"):
        raise ValueError(str(left.get("error") or "sample failed"))
    if not right.get("ok"):
        raise ValueError(str(right.get("error") or "derivative sample failed"))
    return {
        "schema": "soil.mu.plot.v1",
        "kind": "line",
        "title": f"f and f′ · {expression}",
        "source": (
            f"SymEngine native sidecar via fpl:symbolic/math@0.1.0; "
            f"{count} samples on {start}..{end}; derivative {derivative}; "
            "exact symbolic result, approximate sampled values"
        ),
        "x-label": variable,
        "y-label": "value",
        "legend": True,
        "series": [
            {"name": "f", "color": "#2f6fed", "points": _points(left.get("samples") or [])},
            {"name": "f′", "color": "#be123c", "points": _points(right.get("samples") or [])},
        ],
    }


class SymbolicKernel(SoilCanonicalKernel):
    implementation = "soil-symbolic"
    implementation_version = "0.1.0"
    banner = "Soil symbolic Journal · canonical Soil + bounded SymEngine plugin"

    @staticmethod
    def _control(source: str):
        try:
            tree = parse_sexp(source)
        except Exception:
            return None
        if not isinstance(tree, list) or not tree:
            return None
        head = str(tree[0])
        if head not in HEADERS:
            return None
        return HEADERS[head], [str(item) for item in tree[1:]]

    def _send_json(self, value: dict, silent: bool):
        if silent:
            return
        self.send_response(self.iopub_socket, "execute_result", {
            "execution_count": self.execution_count,
            "data": {
                "application/json": value,
                "text/plain": json.dumps(value, indent=2, sort_keys=True),
            },
            "metadata": {"symbolic": {"provider": "fpl:symbolic/math@0.1.0",
                                      "command": "symbolic"}},
        })

    def do_execute(self, code, silent, store_history=True, user_expressions=None,
                   allow_stdin=False, **kwargs):
        control = self._control((code or "").strip())
        if control is None:
            return super().do_execute(code, silent, store_history, user_expressions,
                                      allow_stdin, **kwargs)
        operation, args = control
        try:
            if operation == "plot":
                if len(args) < 5:
                    raise ValueError("usage: (math/plot \"expr\" \"x\" start end count)")
                spec = plot_spec(args[0], args[1], float(args[2]), float(args[3]), int(args[4]))
                if not silent:
                    if MuPresent is not None:
                        widget = MuPresent(spec=spec)
                        self._mu_widget = widget
                        self.send_response(self.iopub_socket, "display_data", {
                            "data": {
                                "application/vnd.jupyter.widget-view+json": {
                                    "model_id": widget.model_id,
                                    "version_major": 2,
                                    "version_minor": 0,
                                },
                                "application/json": spec,
                                "text/plain": f"Mu line: {spec['title']}",
                            },
                            "metadata": {"mu": {"renderer": "present-comm",
                                                "version": MU_RENDERER_VERSION}},
                        })
                    else:
                        self._send_json(spec, silent)
                return {"status": "ok", "execution_count": self.execution_count,
                        "payload": [], "user_expressions": {}}
            result = command(operation, *args)
            if not result.get("ok"):
                message = str(result.get("error") or "symbolic command failed")
                if not silent:
                    self.send_response(self.iopub_socket, "error", {
                        "ename": "SymbolicError", "evalue": message, "traceback": [message],
                    })
                return {"status": "error", "execution_count": self.execution_count,
                        "ename": "SymbolicError", "evalue": message, "traceback": [message]}
            self._send_json(result, silent)
            return {"status": "ok", "execution_count": self.execution_count,
                    "payload": [], "user_expressions": {}}
        except Exception as error:
            message = f"{type(error).__name__}: {error}"
            if not silent:
                self.send_response(self.iopub_socket, "error", {
                    "ename": "SymbolicError", "evalue": message, "traceback": [message],
                })
            return {"status": "error", "execution_count": self.execution_count,
                    "ename": "SymbolicError", "evalue": message, "traceback": [message]}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=SymbolicKernel)
