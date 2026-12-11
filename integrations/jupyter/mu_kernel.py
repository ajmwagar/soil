#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Mu preview Jupyter kernel with typed ipywidgets controls.

The widgets are standard Jupyter Comm objects. Every Run sends the typed values
to the existing Loam external image and the reusable ``lib/mu.soil`` library;
the SVG is the existing Present renderer, not a Python drawing substitute.
"""
import datetime as dt
import hashlib
import json
import os
import sys

try:
    from ipykernel.kernelbase import Kernel
    from ipywidgets import (Button, DatePicker, Dropdown, FloatSlider, HBox, IntSlider,
                            Label, VBox)
except ImportError:  # pragma: no cover
    raise

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mu_bridge import MuBridge  # noqa: E402


class MuKernel(Kernel):
    implementation = "soil-mu-preview"
    implementation_version = "0.1.0"
    language = "soil"
    language_version = "0.1"
    language_info = {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil",
                     "codemirror_mode": {"name": "Common Lisp", "mime": "text/x-common-lisp"}}
    banner = "Soil Mu preview · external image + typed Present SVG"

    def _display(self, data, display_id=None, update=False):
        content = {"data": data, "metadata": {"mu": {"renderer": "present-svg"}}}
        if display_id:
            content["transient"] = {"display_id": display_id}
        self.send_response(self.iopub_socket, "update_display_data" if update else "display_data", content)

    def _show_form(self, form):
        self.send_response(self.iopub_socket, "display_data", {
            "data": {
                "application/vnd.jupyter.widget-view+json": {
                    "model_id": form.model_id, "version_major": 2, "version_minor": 0,
                },
                "text/plain": "Mu typed controls (sine/square, amplitude, frequency, date range)",
            },
            "metadata": {"mu": {"comm": "ipywidgets", "controls": "typed-form"}},
        })

    def _run(self, bridge, mode, amplitude, frequency, start, end):
        days = max(1, (end - start).days + 1)
        count = max(32, min(256, days * 8))
        data = bridge.render(mode.value, amplitude.value, frequency.value, count)
        meta = {"run_id": "mu-" + hashlib.sha256(
                    f"{mode.value}:{amplitude.value}:{frequency.value}:{count}".encode()).hexdigest()[:12],
                "source_revision": bridge.last_run["source_sha256"],
                "input_revision": bridge.last_run["source_sha256"],
                "range": [start.isoformat(), end.isoformat()]}
        self._display({**data, "application/json": {**bridge.last_run, **meta}}, "mu-view", update=True)

    def do_execute(self, code, silent, store_history=True, user_expressions=None,
                   allow_stdin=False, **_):
        source = code.strip()
        if source != "(mu/form)":
            msg = "only (mu/form) is accepted by the Mu preview kernel"
            if not silent:
                self.send_response(self.iopub_socket, "error",
                                   {"ename": "MuFormDenied", "evalue": msg, "traceback": [msg]})
            return {"status": "error", "execution_count": self.execution_count,
                    "ename": "MuFormDenied", "evalue": msg, "traceback": [msg]}
        try:
            bridge = MuBridge()
            bridge.load()
            mode = Dropdown(options=["sine", "square"], value="sine", description="wave")
            amplitude = FloatSlider(value=2.0, min=0.1, max=4.0, step=0.1, description="amplitude")
            frequency = IntSlider(value=4, min=1, max=20, step=1, description="frequency")
            start = DatePicker(value=dt.date(2026, 12, 1), description="start")
            end = DatePicker(value=dt.date(2026, 12, 8), description="end")
            run = Button(description="Run", button_style="primary")
            clear = Button(description="Clear view")
            status = Label(value="Ready · external image + soil:records-free Present SVG")
            form = VBox([mode, amplitude, frequency, HBox([start, end]), HBox([run, clear]), status])
            run.on_click(lambda _: self._run(bridge, mode, amplitude, frequency, start.value, end.value))
            def clear_view(_):
                self._display({"text/plain": "Mu view cleared; shared image remains attached."},
                              "mu-view", update=True)
            clear.on_click(clear_view)
            self._show_form(form)
            self._run(bridge, mode, amplitude, frequency, start.value, end.value)
            return {"status": "ok", "execution_count": self.execution_count,
                    "payload": [], "user_expressions": {}}
        except Exception as error:
            if not silent:
                self.send_response(self.iopub_socket, "error",
                                   {"ename": "MuRenderError", "evalue": str(error), "traceback": [str(error)]})
            return {"status": "error", "execution_count": self.execution_count,
                    "ename": "MuRenderError", "evalue": str(error), "traceback": [str(error)]}

    def do_is_complete(self, code):
        return {"status": "complete"}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=MuKernel)
