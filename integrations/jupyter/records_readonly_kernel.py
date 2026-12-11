#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Read-only records Journal kernel.

This is a separate read-only records handle, not the eval/patch image REPL.
It accepts only a bounded ``soil:records/scan`` form and executes it through the
canonical Soil runtime with the existing ``soil:records`` host binding. No
upsert/delete/apply form reaches the runtime, no credentials or workspace are
provided, and the allowed collection is fixed by the kernelspec.
"""
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from ipykernel.kernelbase import Kernel
except ImportError:  # pragma: no cover
    raise

IMAGE_ID = os.environ.get("RECORDS_IMAGE_ID", "journals-records")
IMAGE_SOCKET = os.environ.get("RECORDS_IMAGE_SOCKET", "/home/ajmwagar/tmp/loam-records-1209/loamd.sock")
LOAMD = os.environ.get("LOAMD_BIN") or shutil.which("loamd") or "loamd"
RECORDS_ROOT = os.environ.get("RECORDS_ROOT", "/home/ajmwagar/tmp/journals-records-fixture")
RECORDS_BOOK = os.environ.get("RECORDS_BOOK", "fpl/dev/journals")
ALLOWED_COLLECTION = os.environ.get("RECORDS_ALLOWED_COLLECTION", "journals.measure")
LIMIT_MAX = int(os.environ.get("RECORDS_LIMIT_MAX", "20"))
SOIL_REPL = os.environ.get("SOIL_REPL", "/home/ajmwagar/src/fungOS/soil/target/release/soil-repl")
SOIL_PRELUDE = os.environ.get("SOIL_PRELUDE", "/home/ajmwagar/src/fungOS/soil/crates/soil-lang/stdlib/prelude.soil")
SOIL_RECORDS_BINDING = os.environ.get("SOIL_RECORDS_BINDING", "/home/ajmwagar/src/fungOS/soil/crates/soil-lang/bindings/soil-records.soil")

SCAN = re.compile(r'^\s*\(soil:records/scan\s+"([^"]+)"\s+nil\s+(\d+)\)\s*$')
WRITE = re.compile(r'^\s*\(soil:records/(upsert|delete|apply|compare-and-swap)\b')


def image_status():
    result = subprocess.run(
        [LOAMD, "image", "status", IMAGE_ID, "--socket", IMAGE_SOCKET],
        capture_output=True, text=True, timeout=20,
    )
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        return {"ok": False, "error": (result.stderr or result.stdout).strip()}
    return payload


def run_scan(collection, limit):
    source = '(println (json-encode (soil:records/scan "%s" nil %d)))\n' % (collection, limit)
    with tempfile.NamedTemporaryFile("w", suffix=".soil", delete=False) as handle:
        handle.write(source)
        path = handle.name
    try:
        result = subprocess.run(
            [SOIL_REPL, "--prelude", SOIL_PRELUDE, "--load", SOIL_RECORDS_BINDING,
             "--records-root", RECORDS_ROOT, "--book", RECORDS_BOOK, "--source", path],
            capture_output=True, text=True, timeout=30,
            env={"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")},
        )
    finally:
        Path(path).unlink(missing_ok=True)
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.startswith("["):
            try:
                return json.loads(line)
            except ValueError:
                pass
    return ["err", (result.stderr or result.stdout or "records runtime returned no JSON").strip()]


def body_value(entry):
    raw = entry.get("body") or []
    try:
        return json.loads(bytes(raw).decode("utf-8"))
    except Exception:
        return {}


def rich_page(page):
    entries = page.get("entries") or []
    rows = []
    values = []
    for entry in entries:
        body = body_value(entry)
        value = body.get("value")
        if isinstance(value, (int, float)):
            values.append(value)
        rows.append((entry.get("key", {}).get("id", ""), entry.get("revision"),
                     entry.get("updated-at-ms"), body.get("metric", ""), value))
    table = ["<table><thead><tr><th>id</th><th>revision</th><th>updated</th><th>metric</th><th>value</th></tr></thead><tbody>"]
    for row in rows:
        table.append("<tr>" + "".join("<td>%s</td>" % html.escape(str(cell)) for cell in row) + "</tr>")
    table.append("</tbody></table>")
    svg = ""
    if values:
        width, height = 520, 140
        maxv = max(values) or 1
        step = width / max(1, len(values))
        bars = []
        for i, value in enumerate(values):
            h = max(2, int((value / maxv) * 90))
            bars.append('<rect x="%.1f" y="%d" width="%.1f" height="%d" fill="#3b82f6"/>'
                        % (i * step + 12, 110 - h, max(4, step - 8), h))
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d">'
               '<text x="12" y="18" font-size="12">journals.measure values</text>%s</svg>'
               % (width, height, "".join(bars)))
    return "".join(table), svg, rows


class RecordsReadOnlyKernel(Kernel):
    implementation = "soil-records-readonly"
    implementation_version = "0.1.0"
    language = "soil"
    language_version = "0.1"
    language_info = {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil",
                     "codemirror_mode": {"name": "Common Lisp", "mime": "text/x-common-lisp"}}
    banner = "Soil records (read-only fixture: %s / %s)" % (RECORDS_BOOK, ALLOWED_COLLECTION)

    def _result(self, data, text=None):
        self.send_response(self.iopub_socket, "execute_result", {
            "execution_count": self.execution_count, "data": data,
            "metadata": {"records_readonly": {"image": IMAGE_ID, "book": RECORDS_BOOK,
                                               "collection": ALLOWED_COLLECTION}},
        })

    def do_execute(self, code, silent, store_history=True, user_expressions=None,
                   allow_stdin=False, **_):
        source = code.strip()
        if source == "(records/status)":
            data = image_status()
            if not silent:
                self._result({"text/plain": json.dumps(data, indent=2, sort_keys=True),
                              "application/json": data})
            return {"status": "ok", "execution_count": self.execution_count,
                    "payload": [], "user_expressions": {}}
        if WRITE.match(source):
            msg = "records write is denied: this Journal handle is read-only"
            return self._fail("RecordsWriteDenied", msg, silent)
        match = SCAN.match(source)
        if not match:
            return self._fail("RecordsFormDenied",
                              "only bounded (soil:records/scan \"collection\" nil LIMIT) is allowed", silent)
        collection, limit_text = match.group(1), match.group(2)
        if collection != ALLOWED_COLLECTION:
            return self._fail("RecordsReadDenied",
                              "collection %r is not authorized for this Desktop/principal" % collection, silent)
        limit = int(limit_text)
        if limit < 1 or limit > LIMIT_MAX:
            return self._fail("RecordsQueryDenied", f"limit must be 1..{LIMIT_MAX}", silent)
        result = run_scan(collection, limit)
        if not isinstance(result, list) or len(result) != 2 or result[0] != "ok":
            return self._fail("RecordsQueryError", json.dumps(result), silent)
        page = result[1]
        table, svg, rows = rich_page(page)
        payload = {"image": image_status(), "book": RECORDS_BOOK, "collection": collection,
                   "limit": limit, "query": source, "page": page}
        data = {"text/plain": json.dumps(payload, indent=2, sort_keys=True),
                "application/json": payload, "text/html": table}
        if svg:
            data["image/svg+xml"] = svg
        if not silent:
            self._result(data)
        return {"status": "ok", "execution_count": self.execution_count,
                "payload": [], "user_expressions": {}}

    def _fail(self, name, value, silent):
        if not silent:
            self.send_response(self.iopub_socket, "error",
                               {"ename": name, "evalue": value, "traceback": [value]})
        return {"status": "error", "execution_count": self.execution_count,
                "ename": name, "evalue": value, "traceback": [value]}

    def do_is_complete(self, code):
        return {"status": "complete"}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=RecordsReadOnlyKernel)
