#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Journal bridge to the installed bounded SymEngine plugin.

The notebook speaks a small high-level Soil form family: ``math/expr`` plus
``math/differentiate``, ``math/simplify``, ``math/substitute``,
``math/evaluate``, ``math/sample``, ``math/plot`` and ``math/explore``. The
bridge validates those forms, calls the same installed ``fpl:symbolic/math``
provider as the REPL, and returns typed results with engine-derived LaTeX.
There is no Python CAS and no raw JSON or IPC plumbing in the notebook.
"""
from __future__ import annotations

import html
import json
import os
import re
import subprocess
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
PROVIDER = "fpl:symbolic/math@0.1.0"
COMMAND = "symbolic"
REACTIVE_SCHEMA = "soil.mu.reactive.v1"
MATH_SCHEMA = "soil.math.result.v1"
VARIABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
MAX_EXPRESSION = 512
MAX_LATEX = 4096
TEND_CONTEXT_VERSION = os.environ.get("TEND_CONTEXT_VERSION", "journals-runtime-1.0.0")
LATEX_FORBIDDEN = re.compile(
    r"\\(?:href|url|html|style|class|includegraphics|require|newcommand|"
    r"renewcommand|def|input|include|write|unicode|catcode|csname|endcsname|"
    r"special|verb|begin|end)\b|<|>",
    re.IGNORECASE,
)

HEADERS = {
    "math/explore": "explore",
    "math/reactive-plot": "reactive-plot",
    "math/derivative": "derivative",
    "math/differentiate": "differentiate",
    "math/simplify": "simplify",
    "math/substitute": "substitute",
    "math/evaluate": "evaluate",
    "math/sample": "sample",
    "math/plot": "plot",
    "math/expr": "expr",
}


def command(operation: str, *args: object) -> dict:
    """Run one bounded operation through the installed Loam command."""
    argv = [LOAM, "run", "--root", COMMAND_ROOT, "--root", SPORE_ROOT,
            COMMAND, operation, *[str(value) for value in args]]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout", "typed": "timeout"}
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


def safe_latex(value) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    return bool(text) and len(text) <= MAX_LATEX and not LATEX_FORBIDDEN.search(text)


def latex_block(value) -> str:
    return "$$%s$$" % value.strip()


def _points(samples: list[dict]) -> list[list[float]]:
    return [[float(item["x"]), float(item["y"])] for item in samples]


def _expr_node(node) -> tuple[str, str]:
    if not isinstance(node, list) or not node or str(node[0]) != "math/expr":
        raise ValueError("expected (math/expr \"expression\" [\"variable\"])")
    if len(node) not in (2, 3):
        raise ValueError("(math/expr) takes an expression and optional variable")
    expression = str(node[1])
    variable = str(node[2]) if len(node) == 3 else "x"
    if not expression or len(expression) > MAX_EXPRESSION:
        raise ValueError("expression must be 1..%d bytes" % MAX_EXPRESSION)
    if not VARIABLE_RE.match(variable):
        raise ValueError("variable must be a simple identifier")
    return expression, variable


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
        "title": "f and f′",
        "source": (
            f"{PROVIDER}; {count} samples on {start}..{end}; "
            f"derivative {derivative}; exact derivative, approximate samples"
        ),
        "x-label": variable,
        "y-label": "value",
        "legend": True,
        "series": [
            {"name": "f", "color": "#2f6fed", "points": _points(left.get("samples") or [])},
            {"name": "f′", "color": "#be123c", "points": _points(right.get("samples") or [])},
        ],
        "_math": {
            "expression": expression,
            "variable": variable,
            "derivative": derivative,
            "derivative_latex": derived.get("latex"),
        },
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
        {"id": "start", "label": "domain start", "kind": "number", "value": start, "step": 0.1},
        {"id": "end", "label": "domain end", "kind": "number", "value": end, "step": 0.1},
        {"id": "count", "label": "samples", "kind": "range", "min": 21, "max": 1001,
         "step": 20, "value": count},
    ]
    return spec


class SymbolicKernel(SoilCanonicalKernel):
    implementation = "soil-symbolic"
    implementation_version = "0.3.0"
    banner = "Soil symbolic Journal · canonical Soil + Tend math wrapper"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        ensure_comm(self)
        self._symbolic_reactive = {}
        self._tend_context_ready = False

    def _ensure_context(self):
        if self._tend_context_ready:
            return
        context = os.environ.get("TEND_CONTEXT", "").strip()
        if not context:
            raise ValueError(
                "this kernel has no Tend package context; set TEND_CONTEXT to "
                "the resolved tend.context.soil and restart the kernel")
        workspace = os.environ.get("TEND_WORKSPACE", "").strip()
        path = context if os.path.isabs(context) else os.path.join(workspace, context)
        try:
            with open(path, "r", encoding="utf-8") as stream:
                context_source = stream.read()
        except OSError as error:
            raise ValueError(
                "missing Tend package context; run `tend lock` in the "
                "Journals workspace, then restart the kernel. %s" % error)
        loaded = self.repl.execute(context_source)
        loaded_text = str(loaded.text or "")
        if not loaded.ok or loaded_text.lstrip().startswith("(err"):
            raise ValueError(
                "Tend package context failed closed; run `tend lock` in the "
                "Journals workspace, then restart the kernel. " +
                str(loaded.message or loaded_text or "")[:800])
        result = self.repl.execute("(list (math/version) (journals-runtime:version))")
        text = result.text or "" if result.ok else (result.message or "")
        if not result.ok or "1.0.0" not in text:
            raise ValueError(
                "missing or stale Tend package context; run `tend lock` in the "
                "Journals workspace, then restart the kernel. " + str(text)[:500])
        self._tend_context_ready = True

    @staticmethod
    def _tree(source: str):
        try:
            tree = parse_sexp(source)
        except Exception:
            return None
        return tree if isinstance(tree, list) and tree else None

    @staticmethod
    def _control(source: str):
        tree = SymbolicKernel._tree(source)
        if tree is None:
            return None
        head = str(tree[0])
        if head not in HEADERS:
            return None
        return HEADERS[head], tree

    def _metadata(self, operation: str, result: dict, expression: str | None = None,
                  variable: str | None = None) -> dict:
        return {
            "math": {
                "schema": MATH_SCHEMA,
                "provider": PROVIDER,
                "command": COMMAND,
                "operation": operation,
                "precision": result.get("precision"),
                "expression": result.get("expression"),
                "latex": result.get("latex"),
                "numeric": result.get("numeric"),
                "input": expression,
                "variable": variable,
                "limits": {
                    "max_expression_bytes": 4096,
                    "max_result_bytes": 65536,
                    "max_terms": 512,
                    "timeout_ms": 5000,
                    "timeout": "hard preemptive worker process",
                },
            }
        }

    def _send_math(self, data: dict, metadata: dict, silent: bool):
        if silent:
            return
        self.send_response(self.iopub_socket, "display_data", {
            "data": data,
            "metadata": metadata,
        })

    def _outcome_data(self, result: dict, prefix: str | None = None) -> dict:
        expression = str(result.get("expression") or "nil")
        plain = f"{prefix}: {expression}" if prefix else expression
        data = {"text/plain": plain}
        latex = result.get("latex")
        if safe_latex(latex):
            body = latex_block(latex)
            data["text/latex"] = (latex_block(prefix + " = " + latex) if prefix
                                  else body)
        return data

    def _send_outcome(self, operation: str, result: dict, silent: bool,
                      expression: str | None = None, variable: str | None = None,
                      prefix: str | None = None):
        data = self._outcome_data(result, prefix)
        self._send_math(data, self._metadata(operation, result, expression, variable), silent)

    def _send_numeric(self, result: dict, silent: bool, label: str = "value"):
        numeric = result.get("numeric")
        text = "nil" if numeric is None else f"{numeric:.12g}"
        data = {"text/plain": f"{label} = {text}"}
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*\([-+0-9.eE]+\)$", label):
            data["text/latex"] = latex_block(f"{label} = {text}")
        self._send_math(data, self._metadata("evaluate", result), silent)

    def _send_plot_equation(self, spec: dict, silent: bool,
                            display_id: str | None = None, update: bool = False):
        if silent:
            return
        math = spec.get("_math") or {}
        latex = math.get("derivative_latex")
        data = {"text/plain": f"f′({math.get('variable', 'x')}) = {math.get('derivative', '')}"}
        if safe_latex(latex):
            data["text/latex"] = latex_block(
                f"f'({math.get('variable', 'x')}) = {latex}")
        meta = {"math": {"schema": MATH_SCHEMA, "provider": PROVIDER,
                         "operation": "plot", "expression": math.get("expression"),
                         "variable": math.get("variable"),
                         "derivative": math.get("derivative"), "latex": latex}}
        message = "update_display_data" if update else "display_data"
        response = {"data": data, "metadata": meta}
        if display_id:
            response["transient"] = {"display_id": display_id}
        self.send_response(self.iopub_socket, message, response)

    def _send_reactive_plot(self, spec, silent: bool = False):
        if MuPresent is None:
            raise ValueError("MuPresent renderer is unavailable")
        widget = MuPresent(spec=spec)
        key = "symbolic-%s" % widget.model_id
        equation_id = key + ":equation"
        self._send_plot_equation(spec, silent, equation_id)
        math = spec.get("_math") or {}
        context = {"widget": widget, "equation_display_id": equation_id,
                   "args": [math.get("expression", ""), math.get("variable", "x"),
                            spec.get("controls", [{}])[1].get("value", -2.5),
                            spec.get("controls", [{}])[2].get("value", 2.5),
                            spec.get("controls", [{}])[3].get("value", 121)]}
        self._symbolic_reactive[key] = context
        widget.observe(lambda change, ctx=context: self._reactive_event(ctx, change.get("new")),
                       names="last_event")
        if silent:
            return
        self.send_response(self.iopub_socket, "display_data", {
            "data": {
                "application/vnd.jupyter.widget-view+json": {
                    "model_id": widget.model_id, "version_major": 2, "version_minor": 0,
                },
                "text/plain": "Mu line: f and f′",
            },
            "metadata": {"mu": {"renderer": "present-comm",
                                "version": MU_RENDERER_VERSION,
                                "schema": REACTIVE_SCHEMA,
                                "provider": PROVIDER},
                         "math": self._metadata("explore", {}, math.get("expression"),
                                                math.get("variable"))["math"]},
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
            spec = reactive_plot_spec(str(arguments[0]), str(arguments[1]),
                                      float(arguments[2]), float(arguments[3]),
                                      int(arguments[4]))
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
        self._send_plot_equation(spec, False, context.get("equation_display_id"), update=True)

    def _fail(self, ename: str, message: str, silent: bool):
        if not silent:
            self.send_response(self.iopub_socket, "error", {
                "ename": ename, "evalue": message, "traceback": [message],
            })
        return {"status": "error", "execution_count": self.execution_count,
                "ename": ename, "evalue": message, "traceback": [message]}

    def _dispatch_math(self, operation: str, tree: list, silent: bool):
        if operation == "expr":
            expression, variable = _expr_node(tree)
            result = command("simplify", expression)
            if not result.get("ok"):
                return self._fail("SymbolicError", str(result.get("error") or "simplify failed"), silent)
            self._send_outcome("expr", result, silent, expression, variable,
                               prefix=f"f({variable})")
        elif operation in ("differentiate", "derivative"):
            if len(tree) != 2:
                return self._fail("SymbolicError", "usage: (math/differentiate (math/expr \"expr\" \"x\"))", silent)
            expression, variable = _expr_node(tree[1])
            result = command("derivative", expression, variable)
            if not result.get("ok"):
                return self._fail("SymbolicError", str(result.get("error") or "derivative failed"), silent)
            self._send_outcome("differentiate", result, silent, expression, variable,
                               prefix=f"f'({variable})")
        elif operation == "simplify":
            node = tree[1] if len(tree) == 2 else tree
            expression, variable = _expr_node(node)
            result = command("simplify", expression)
            if not result.get("ok"):
                return self._fail("SymbolicError", str(result.get("error") or "simplify failed"), silent)
            self._send_outcome("simplify", result, silent, expression, variable)
        elif operation == "substitute":
            if len(tree) != 3:
                return self._fail("SymbolicError", "usage: (math/substitute (math/expr ...) \"replacement\")", silent)
            expression, variable = _expr_node(tree[1])
            replacement = str(tree[2])
            result = command("substitute", expression, variable, replacement)
            if not result.get("ok"):
                return self._fail("SymbolicError", str(result.get("error") or "substitute failed"), silent)
            self._send_outcome("substitute", result, silent, expression, variable)
        elif operation == "evaluate":
            if len(tree) != 3:
                return self._fail("SymbolicError", "usage: (math/evaluate (math/expr ...) \"x=2\")", silent)
            expression, variable = _expr_node(tree[1])
            result = command("evaluate", expression, str(tree[2]))
            if not result.get("ok"):
                return self._fail("SymbolicError", str(result.get("error") or "evaluate failed"), silent)
            assignment = str(tree[2]).replace(" ", "")
            if assignment.count("=") == 1:
                label = f"f({assignment.split('=')[1]})"
            else:
                label = assignment
            self._send_numeric(result, silent, label)
        elif operation == "sample":
            if len(tree) < 5:
                return self._fail("SymbolicError", "usage: (math/sample (math/expr ...) start end count)", silent)
            expression, variable = _expr_node(tree[1])
            result = command("sample", expression, variable, *[str(x) for x in tree[2:5]])
            if not result.get("ok"):
                return self._fail("SymbolicError", str(result.get("error") or "sample failed"), silent)
            samples = result.get("samples") or []
            self._send_math({"text/plain": f"{len(samples)} samples on {tree[2]}..{tree[3]}"},
                            self._metadata("sample", result, expression, variable), silent)
        elif operation in ("plot", "explore", "reactive-plot"):
            if operation == "reactive-plot":
                # Backward-compatible flat form.
                if len(tree) < 6:
                    return self._fail("SymbolicError", "usage: (math/explore (math/expr ...) start end count)", silent)
                expression, variable = str(tree[1]), str(tree[2])
                start, end, count = float(tree[3]), float(tree[4]), int(tree[5])
            else:
                if len(tree) not in (2, 3, 4, 5):
                    return self._fail("SymbolicError", "usage: (math/plot (math/expr ...) [start end count])", silent)
                expression, variable = _expr_node(tree[1])
                start = float(tree[2]) if len(tree) > 2 else -2.5
                end = float(tree[3]) if len(tree) > 3 else 2.5
                count = int(tree[4]) if len(tree) > 4 else 121
            spec = reactive_plot_spec(expression, variable, start, end, count)
            self._send_reactive_plot(spec, silent)
        else:
            return None
        return {"status": "ok", "execution_count": self.execution_count,
                "payload": [], "user_expressions": {}}

    def do_execute(self, code, silent, store_history=True, user_expressions=None,
                   allow_stdin=False, **kwargs):
        control = self._control((code or "").strip())
        if control is None:
            return super().do_execute(code, silent, store_history, user_expressions,
                                      allow_stdin, **kwargs)
        operation, tree = control
        try:
            self._ensure_context()
            handled = self._dispatch_math(operation, tree, silent)
            if handled is not None:
                return handled
        except (TypeError, ValueError) as error:
            return self._fail("SymbolicError", str(error), silent)
        except Exception as error:
            return self._fail(type(error).__name__, str(error), silent)
        return self._fail("SymbolicError", "unsupported math form", silent)


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=SymbolicKernel)
