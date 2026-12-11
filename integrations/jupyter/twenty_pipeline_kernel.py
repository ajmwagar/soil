#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Read-only Twenty sales pipeline Journal kernel.

Only the existing Twenty MCP provider is used. The provider is an installed
read-only connector with no write credential; this kernel never calls a write
operation, never opens a CRM database, and never embeds credentials.
"""
import hashlib
import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

try:
    from ipykernel.kernelbase import Kernel
except ImportError:  # pragma: no cover
    raise

NODE = os.environ.get("NODE_BIN", "/usr/bin/node")
PROBE = os.environ.get("TWENTY_PROBE", "/home/ajmwagar/src/soil-jupyter-kernel-1209/integrations/jupyter/twenty_provider_read.mjs")
PRINCIPAL = os.environ.get("TWENTY_PRINCIPAL", "avery@fpl.dev")
REPORT = re.compile(r"^\s*\(pipeline/report\b(.*)\)\s*$", re.S)
OPTION = re.compile(r'\(([a-z][a-z0-9-]*)\s+"([^"]*)"\)')


def probe():
    env = {
        "PATH": "/home/ajmwagar/.local/bin:/usr/local/bin:/usr/bin:/bin",
        "HOME": os.environ.get("HOME", "/home/ajmwagar"),
        "GEODE_SOCKET": os.environ.get("GEODE_SOCKET", "/home/ajmwagar/.geode/geode.sock"),
        "MYCELIUM_MCP_PROVIDERS_DIR": os.environ.get("MYCELIUM_MCP_PROVIDERS_DIR", "/home/ajmwagar/.config/mycelium/mcp/providers"),
        "TWENTY_PRINCIPAL": PRINCIPAL,
        "TWENTY_SUBJECT": PRINCIPAL,
    }
    result = subprocess.run([NODE, PROBE], capture_output=True, text=True, timeout=45, env=env)
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except Exception:
        return {"available": False, "error": (result.stderr or result.stdout or "provider probe failed").strip()[:1000]}


class SalesPipelineKernel(Kernel):
    implementation = "soil-twenty-pipeline-readonly"
    implementation_version = "0.1.0"
    language = "soil"
    language_version = "0.1"
    language_info = {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil",
                     "codemirror_mode": {"name": "Common Lisp", "mime": "text/x-common-lisp"}}
    banner = "Twenty sales pipeline · read-only provider"

    def _render(self, value):
        counts = value.get("counts") or {}
        rows = value.get("stages") or []
        table = ["<table><thead><tr><th>pipeline status</th><th>provider</th><th>stages</th><th>known value</th><th>deals</th></tr></thead><tbody>"]
        table.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            html.escape(str(value.get("status"))), html.escape(str(value.get("provider"))),
            html.escape(str(counts.get("stages", "unavailable"))),
            html.escape(str(counts.get("known_value", "unavailable"))),
            html.escape(str(counts.get("deals", "unavailable")))))
        table.append("</tbody></table>")
        svg = ""
        if rows:
            width, height = 640, 180
            maxv = max([r.get("value", 0) for r in rows] or [1]) or 1
            bars = []
            for i, row in enumerate(rows):
                h = max(2, int((row.get("value", 0) / maxv) * 110))
                bars.append('<rect x="%d" y="%d" width="70" height="%d" fill="#2563eb"/>' % (20 + i * 100, 140 - h, h))
                bars.append('<text x="%d" y="160" font-size="11">%s</text>' % (20 + i * 100, html.escape(str(row.get("stage", "")))))
            svg = '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d">%s</svg>' % (width, height, "".join(bars))
        data = {"text/plain": json.dumps(value, indent=2, sort_keys=True), "application/json": value, "text/html": "".join(table)}
        if svg:
            data["image/svg+xml"] = svg
        return data

    def do_execute(self, code, silent, store_history=True, user_expressions=None, allow_stdin=False, **_):
        source = code.strip()
        if source == "(pipeline/clear)":
            self.send_response(self.iopub_socket, "clear_output", {"wait": False})
            return {"status": "ok", "execution_count": self.execution_count, "payload": [], "user_expressions": {}}
        match = REPORT.match(source)
        if not match:
            msg = "only (pipeline/report ...) or (pipeline/clear) is accepted"
            return self._fail("PipelineFormDenied", msg, silent)
        opts = dict(OPTION.findall(match.group(1)))
        raw = probe()
        provider = raw.get("provider") or {}
        value = {
            "schema": "soil.jupyter.twenty_pipeline.report.v1",
            "run_id": "pipeline-" + hashlib.sha256(source.encode()).hexdigest()[:12],
            "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "parameters": opts or {"as_of": "unavailable", "start": "unavailable", "end": "unavailable"},
            "provider": provider.get("id", "twenty"),
            "provider_available": bool(raw.get("available")),
            "status": "ready" if raw.get("available") else "unavailable",
            "error": raw.get("error"),
            "schema_contract": "Twenty MCP provider operations: identity, capabilities, describe-object, search, get-record, record-activity; no WIT package exists",
            "counts": {},
            "stages": [],
            "missing": ["credential/binding" if not raw.get("available") else "schema/data coverage"],
            "note": "No counts or deal values are invented. Unavailable is an explicit result.",
        }
        if raw.get("available"):
            value["described"] = raw.get("described")
            value["records"] = raw.get("records")
        data = self._render(value)
        if not silent:
            self.send_response(self.iopub_socket, "execute_result", {
                "execution_count": self.execution_count, "data": data,
                "metadata": {"twenty_pipeline": {"run_id": value["run_id"], "provider": value["provider"]}},
            })
        return {"status": "ok", "execution_count": self.execution_count, "payload": [], "user_expressions": {}}

    def _fail(self, name, msg, silent):
        if not silent:
            self.send_response(self.iopub_socket, "error", {"ename": name, "evalue": msg, "traceback": [msg]})
        return {"status": "error", "execution_count": self.execution_count, "ename": name, "evalue": msg, "traceback": [msg]}

    def do_is_complete(self, code):
        return {"status": "complete"}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=SalesPipelineKernel)
