#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Parameterized read-only FPL scrum/burndown Journal.

The only data read is the existing ``soil:records/scan`` WIT call against the
authorized ``fpl/avery/marbles`` book. The kernel never writes records, never
resets the image, and accepts only a small ``(scrum/report ...)`` parameter form.
"""
import datetime as dt
import hashlib
import html
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from ipykernel.kernelbase import Kernel
except ImportError:  # pragma: no cover
    raise

IMAGE_ID = os.environ.get("SCRUM_IMAGE_ID", "journals-scrum")
IMAGE_SOCKET = os.environ.get("SCRUM_IMAGE_SOCKET", "/home/ajmwagar/tmp/loam-records-1209/loamd.sock")
LOAMD = os.environ.get("LOAMD_BIN") or "loamd"
RECORDS_ROOT = os.environ.get("SCRUM_RECORDS_ROOT", "/home/ajmwagar/.local/share/fungos/records")
RECORDS_BOOK = os.environ.get("SCRUM_RECORDS_BOOK", "fpl/avery/marbles")
SOIL_REPL = os.environ.get("SOIL_REPL", "/home/ajmwagar/src/fungOS/soil/target/release/soil-repl")
SOIL_PRELUDE = os.environ.get("SOIL_PRELUDE", "/home/ajmwagar/src/fungOS/soil/crates/soil-lang/stdlib/prelude.soil")
SOIL_RECORDS_BINDING = os.environ.get("SOIL_RECORDS_BINDING", "/home/ajmwagar/src/fungOS/soil/crates/soil-lang/bindings/soil-records.soil")
CATEGORIES = {"open", "closed", "in_progress", "review", "blocked", "deferred"}

REPORT = re.compile(r"^\s*\(scrum/report\b(.*)\)\s*$", re.S)
OPTION = re.compile(r'\(([a-z][a-z0-9-]*)\s+"([^"]*)"\)')


def image_status():
    result = subprocess.run([LOAMD, "image", "status", IMAGE_ID, "--socket", IMAGE_SOCKET],
                            capture_output=True, text=True, timeout=20)
    try:
        return json.loads(result.stdout)
    except ValueError:
        return {"ok": False, "error": (result.stderr or result.stdout).strip()}


def scan_records(limit=30000):
    source = '(println (json-encode (soil:records/scan "" nil %d)))\n' % limit
    with tempfile.NamedTemporaryFile("w", suffix=".soil", delete=False) as handle:
        handle.write(source)
        path = handle.name
    try:
        result = subprocess.run(
            [SOIL_REPL, "--prelude", SOIL_PRELUDE, "--load", SOIL_RECORDS_BINDING,
             "--records-root", RECORDS_ROOT, "--book", RECORDS_BOOK, "--source", path],
            capture_output=True, text=True, timeout=45,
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


def body(entry):
    try:
        return json.loads(bytes(entry.get("body") or []).decode("utf-8"))
    except Exception:
        return {}


def is_clear_control(source):
    """Accept the documented clear cell, including its explanatory comment lines."""
    lines = []
    for line in source.splitlines():
        code = line.split(";", 1)[0].strip()
        if code:
            lines.append(code)
    return "\n".join(lines).strip() == "(scrum/clear)"


def parse_config(source):
    match = REPORT.match(source)
    if not match:
        raise ValueError("use (scrum/report (project \"mycelium-program\") ...)")
    values = dict(OPTION.findall(match.group(1)))
    required = {"project", "timezone", "start", "end", "as-of"}
    missing = sorted(required - set(values))
    if missing:
        raise ValueError("missing report parameters: " + ", ".join(missing))
    try:
        tz = ZoneInfo(values["timezone"])
    except Exception as error:
        raise ValueError(f"invalid timezone: {error}")
    start = dt.date.fromisoformat(values["start"])
    end = dt.date.fromisoformat(values["end"])
    as_of = dt.date.fromisoformat(values["as-of"])
    if end < start:
        raise ValueError("end must not precede start")
    status = values.get("status", "all")
    if status != "all" and status not in CATEGORIES:
        raise ValueError("status must be all or " + "/".join(sorted(CATEGORIES)))
    group = values.get("group-by", "status")
    if group not in {"status", "project", "assignee"}:
        raise ValueError("group-by must be status/project/assignee")
    return {**values, "tz": tz, "start": start, "end": end, "as_of": as_of,
            "status_filter": status, "group_by": group}


def at_ms(day, tz, hour=0):
    return int(dt.datetime.combine(day, dt.time(hour, 0), tzinfo=tz).timestamp() * 1000)


def build_report(config, result):
    if not isinstance(result, list) or len(result) != 2 or result[0] != "ok":
        raise ValueError(json.dumps(result))
    entries = result[1].get("entries") or []
    issues, events = [], []
    for entry in entries:
        fields = body(entry)
        if entry.get("schema") == "marbles.issue@1":
            issues.append({"id": fields.get("id") or entry.get("key", {}).get("id", ""),
                           "revision": entry.get("revision"), "updated": entry.get("updated-at-ms"),
                           "fields": fields})
        elif entry.get("schema") == "marbles.marbles_event@1":
            events.append(fields)
    project = config["project"]
    selected = [row for row in issues if row["fields"].get("project") == project]
    if config["status_filter"] != "all":
        selected = [row for row in selected if row["fields"].get("status") == config["status_filter"]]
    issue_ids = {row["id"] for row in selected}
    events = [event for event in events if event.get("issue_id") in issue_ids]
    by_issue = {row["id"]: row for row in selected}
    closed_events = {}
    created_events = set()
    for event in events:
        issue_id = event.get("issue_id")
        if event.get("event") == "created":
            created_events.add(issue_id)
        if event.get("event") == "closed":
            ts = event.get("ts")
            if isinstance(ts, (int, float)):
                closed_events[issue_id] = min(closed_events.get(issue_id, ts), ts)
    rows = []
    reopened = []
    fallback_closed = []
    missing_created = []
    for row in selected:
        fields = row["fields"]
        created = fields.get("created_at")
        close = closed_events.get(row["id"])
        if close is None and fields.get("closed_at"):
            close = fields.get("closed_at")
            fallback_closed.append(row["id"])
        status = fields.get("status")
        if status != "closed" and row["id"] in closed_events:
            reopened.append(row["id"])
        if row["id"] not in created_events:
            missing_created.append(row["id"])
        rows.append({**row, "created_ts": created, "closed_ts": close, "current": status})
    grouped = {}
    for row in rows:
        key = row["fields"].get(config["group_by"].replace("-", "_")) or "(none)"
        grouped[str(key)] = grouped.get(str(key), 0) + 1
    first = at_ms(config["start"], config["tz"]) // 1000
    last = min(at_ms(config["end"], config["tz"], 23) // 1000,
               at_ms(config["as_of"], config["tz"], 23) // 1000)
    days = []
    current = config["start"]
    final = min(config["end"], config["as_of"])
    while current <= final:
        cutoff = at_ms(current, config["tz"], 23) // 1000
        if cutoff < first:
            cutoff = first
        created = sum(1 for row in rows if isinstance(row["created_ts"], (int, float))
                      and config["start"] <= dt.datetime.fromtimestamp(row["created_ts"], config["tz"]).date() <= current)
        open_count = 0
        for row in rows:
            c = row["created_ts"]
            if not isinstance(c, (int, float)) or c > cutoff:
                continue
            close = row["closed_ts"]
            if not isinstance(close, (int, float)) or close > cutoff:
                open_count += 1
        days.append({"date": current.isoformat(), "open": open_count, "created": created})
        current += dt.timedelta(days=1)
    scope = [row["id"] for row in rows if isinstance(row["created_ts"], (int, float))
             and config["start"] <= dt.datetime.fromtimestamp(row["created_ts"], config["tz"]).date() <= config["as_of"]]
    completed = [row["id"] for row in rows if isinstance(row["closed_ts"], (int, float))
                 and config["start"] <= dt.datetime.fromtimestamp(row["closed_ts"], config["tz"]).date() <= config["as_of"]]
    input_revision = max((row["updated"] or 0 for row in selected), default=0)
    run_hash = hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode()).hexdigest()[:12]
    return {
        "run_id": "scrum-" + run_hash,
        "image": image_status(),
        "book": RECORDS_BOOK, "project": project, "timezone": config["timezone"],
        "start": config["start"].isoformat(), "end": config["end"].isoformat(),
        "as_of": config["as_of"].isoformat(), "group_by": config["group_by"],
        "status_filter": config["status_filter"], "input_revision": input_revision,
        "query": "(soil:records/scan \"\" nil 30000)",
        "counts": {"issues": len(rows), "open_at_as_of": days[-1]["open"] if days else 0,
                   "scope_added_in_window": len(scope), "completed_in_window": len(completed),
                   "reopened_current_state": len(reopened), "closed_at_fallback": len(fallback_closed),
                   "missing_created_event": len(missing_created),
                   "event_rows": len(events)},
        "grouped": grouped, "days": days, "reopened": reopened[:50],
        "closed_at_fallback_ids": fallback_closed[:50],
        "missing_created_event_ids": missing_created[:50],
        "coverage": {"first_event": min((e.get("ts") for e in events if isinstance(e.get("ts"), (int, float))), default=None),
                     "last_event": max((e.get("ts") for e in events if isinstance(e.get("ts"), (int, float))), default=None),
                     "note": "reopen timestamps are not recorded; reopened rows are counted from current status"},
        "rows": [{"id": row["id"], "status": row["current"], "created_ts": row["created_ts"],
                  "closed_ts": row["closed_ts"], "revision": row["revision"]} for row in rows],
    }


def render(report):
    rows = report["rows"]
    table = ["<table><thead><tr><th>run</th><th>project</th><th>issues</th><th>open at as-of</th><th>scope added</th><th>completed</th><th>reopened</th><th>missing created event</th></tr></thead><tbody>"]
    table.append("<tr>" + "".join("<td>%s</td>" % html.escape(str(x)) for x in (
        report["run_id"], report["project"], report["counts"]["issues"], report["counts"]["open_at_as_of"],
        report["counts"]["scope_added_in_window"], report["counts"]["completed_in_window"],
        report["counts"]["reopened_current_state"], report["counts"]["missing_created_event"])) + "</tr></tbody></table>")
    width, height = 640, 220
    max_open = max((d["open"] for d in report["days"]), default=1) or 1
    points = []
    for i, day in enumerate(report["days"]):
        x = 30 + (width - 60) * (i / max(1, len(report["days"]) - 1))
        y = 180 - 140 * (day["open"] / max_open)
        points.append("%.1f,%.1f" % (x, y))
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d">'
           '<text x="12" y="18" font-size="12">%s burndown as of %s</text>'
           '<polyline fill="none" stroke="#2563eb" stroke-width="2" points="%s"/></svg>'
           % (width, height, html.escape(report["project"]), report["as_of"], " ".join(points)))
    return "".join(table), svg


class ScrumKernel(Kernel):
    implementation = "soil-scrum-readonly"
    implementation_version = "0.1.0"
    language = "soil"
    language_version = "0.1"
    language_info = {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil",
                     "codemirror_mode": {"name": "Common Lisp", "mime": "text/x-common-lisp"}}
    banner = "FPL scrum · read-only Marbles/Records"

    def do_execute(self, code, silent, store_history=True, user_expressions=None,
                   allow_stdin=False, **_):
        source = code.strip()
        if is_clear_control(source):
            self.send_response(self.iopub_socket, "clear_output", {"wait": False})
            return {"status": "ok", "execution_count": self.execution_count,
                    "payload": [], "user_expressions": {}}
        try:
            config = parse_config(source)
            raw = scan_records(30000)
            report = build_report(config, raw)
            report["source_sha256"] = hashlib.sha256(source.encode()).hexdigest()
            report["source_revision"] = report["run_id"]
            table, svg = render(report)
            data = {"text/plain": json.dumps(report, indent=2, sort_keys=True),
                    "application/json": report, "text/html": table,
                    "image/svg+xml": svg}
            if not silent:
                self.send_response(self.iopub_socket, "execute_result", {
                    "execution_count": self.execution_count, "data": data,
                    "metadata": {"scrum": {"run_id": report["run_id"],
                                            "source_sha256": report["source_sha256"],
                                            "input_revision": report["input_revision"]}},
                })
            return {"status": "ok", "execution_count": self.execution_count,
                    "payload": [], "user_expressions": {}}
        except Exception as error:
            message = str(error)
            if not silent:
                self.send_response(self.iopub_socket, "error",
                                   {"ename": "ScrumReportError", "evalue": message, "traceback": [message]})
            return {"status": "error", "execution_count": self.execution_count,
                    "ename": "ScrumReportError", "evalue": message, "traceback": [message]}

    def do_is_complete(self, code):
        return {"status": "complete"}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=ScrumKernel)
