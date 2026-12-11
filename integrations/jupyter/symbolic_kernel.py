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
import re
import subprocess
import time
from pathlib import Path

from canonical_kernel import SoilCanonicalKernel, parse_sexp
from kernel_comm import ensure_comm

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
    "math/reactive-plot": "reactive-plot",
    "math/derivative": "derivative",
    "math/simplify": "simplify",
    "math/substitute": "substitute",
    "math/evaluate": "evaluate",
    "math/sample": "sample",
    "math/plot": "plot",
}
REACTIVE_SCHEMA = "soil.mu.reactive.v1"
VARIABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
MAX_EXPRESSION = 512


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
    if not value.get("ok") and str(value.get("error", "")).strip().lower() == "timeout":
        value["error"] = "timeout"
        value["typed"] = "timeout"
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


def reactive_plot_spec(expression: str, variable: str, start: float, end: float,
                       count: int) -> dict:
    if not expression or len(expression) > MAX_EXPRESSION:
        raise ValueError("expression must be 1..%d bytes" % MAX_EXPRESSION)
    if not VARIABLE_RE.match(variable):
        raise ValueError("variable must be a simple identifier")
    if not (-1e6 <= start <= 1e6 and -1e6 <= end <= 1e6) or start == end:
        raise ValueError("sampling window must be finite, bounded and non-empty")
    if not (2 <= count <= 4096):
        raise ValueError("sample count must be 2..4096")
    spec = plot_spec(expression, variable, start, end, count)
    spec["controls"] = [
        {"id": "expression", "label": "expression", "kind": "text", "value": expression},
        {"id": "start", "label": "start", "kind": "number", "value": start, "step": 0.1},
        {"id": "end", "label": "end", "kind": "number", "value": end, "step": 0.1},
        {"id": "count", "label": "samples", "kind": "range", "min": 21, "max": 1001,
         "step": 20, "value": count},
    ]
    return spec


class SymbolicKernel(SoilCanonicalKernel):
    implementation = "soil-symbolic"
    implementation_version = "0.2.0"
    banner = "Soil symbolic Journal · canonical Soil + bounded SymEngine plugin"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        ensure_comm(self)
        self._symbolic_reactive = {}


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

    def _send_reactive_plot(self, spec, args):
        if MuPresent is None:
            raise ValueError("MuPresent renderer is unavailable")
        widget = MuPresent(spec=spec)
        key = "symbolic-%s" % widget.model_id
        context = {"widget": widget, "args": list(args)}
        self._symbolic_reactive[key] = context
        widget.observe(lambda change, ctx=context: self._reactive_event(ctx, change.get("new")),
                       names="last_event")
        self.send_response(self.iopub_socket, "display_data", {
            "data": {
                "application/vnd.jupyter.widget-view+json": {
                    "model_id": widget.model_id, "version_major": 2, "version_minor": 0,
                },
                "application/json": spec,
                "text/plain": f"Mu line: {spec['title']}",
            },
            "metadata": {"mu": {"renderer": "present-comm",
                                "version": MU_RENDERER_VERSION,
                                "schema": REACTIVE_SCHEMA}},
            "transient": {"display_id": key},
        })

    def _reactive_event(self, context, event):
        if not isinstance(event, dict) or event.get("kind") != "parameter":
            return
        parameter = str(event.get("parameter", ""))
        arguments = list(context["args"])
        try:
            value = event.get("value")
            if parameter == "expression":
                expression = str(value)
                if not expression or len(expression) > MAX_EXPRESSION:
                    raise ValueError("expression must be 1..%d bytes" % MAX_EXPRESSION)
                arguments[0] = expression
            elif parameter == "start":
                arguments[2] = float(value)
            elif parameter == "end":
                arguments[3] = float(value)
            elif parameter == "count":
                arguments[4] = int(float(value))
            else:
                return
            spec = reactive_plot_spec(arguments[0], arguments[1], float(arguments[2]),
                                      float(arguments[3]), int(arguments[4]))
        except (TypeError, ValueError, subprocess.SubprocessError) as error:
            widget = context["widget"]
            widget.spec = {
                "schema": "soil.mu.plot.v1", "kind": "line",
                "title": "Symbolic update failed", "series": [],
                "source": str(error)[:1000], "controls": widget.spec.get("controls", []),
            }
            widget.status = "stale: " + str(error)[:300]
            widget.send_state()
            return
        context["args"] = arguments
        widget = context["widget"]
        widget.spec = spec
        widget.status = "ready"
        widget.send_state()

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
            if operation == "reactive-plot":
                if len(args) < 5:
                    raise ValueError("usage: (math/reactive-plot \"expr\" \"x\" start end count)")
                spec = reactive_plot_spec(args[0], args[1], float(args[2]),
                                          float(args[3]), int(args[4]))
                if not silent:
                    self._send_reactive_plot(spec, args)
                return {"status": "ok", "execution_count": self.execution_count,
                        "payload": [], "user_expressions": {}}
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
