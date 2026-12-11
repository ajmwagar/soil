#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Parameterized read-only FPL scrum/burndown Journal.

The only data read is the existing ``soil:records/scan`` WIT call against the
authorized ``fpl/avery/marbles`` book. The kernel never writes records, never
resets the image, and accepts only a small ``(scrum/report ...)`` parameter form.
"""
import base64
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
        closed_today = 0
        for row in rows:
            close = row["closed_ts"]
            if isinstance(close, (int, float)) and dt.datetime.fromtimestamp(close, config["tz"]).date() == current:
                closed_today += 1
        days.append({"date": current.isoformat(), "open": open_count, "created": created, "completed": closed_today})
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
    counts = report["counts"]
    days = report["days"]
    width, height = 760, 250
    left, right, top, bottom = 48, 18, 18, 38
    plot_w = width - left - right
    plot_h = height - top - bottom
    max_open = max((d["open"] for d in days), default=1) or 1
    top_value = max_open * 1.08
    points = []
    for i, day in enumerate(days):
        x = left + plot_w * (i / max(1, len(days) - 1))
        y = top + plot_h * (1 - day["open"] / top_value)
        points.append((x, y))
    poly = " ".join("%.1f,%.1f" % point for point in points)
    area = ""
    if points:
        area = "%.1f,%.1f %s %.1f,%.1f" % (left, top + plot_h, poly, left + plot_w, top + plot_h)
    grid = []
    for step in range(5):
        value = top_value * step / 4
        y = top + plot_h * (1 - value / top_value)
        grid.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e7e7ec" stroke-dasharray="2 5"/>' % (left, y, left + plot_w, y))
        grid.append('<text x="%d" y="%.1f" text-anchor="end" font-size="10.5" fill="#6b7280">%d</text>' % (left - 8, y + 3.5, round(value)))
    x_ticks = []
    if days:
        for idx in sorted({0, len(days)//5, 2*len(days)//5, 3*len(days)//5, 4*len(days)//5, len(days)-1}):
            day = days[idx]
            x = left + plot_w * (idx / max(1, len(days) - 1))
            label = day["date"][5:]
            x_ticks.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="#c9c9d1"/>' % (x, top + plot_h, x, top + plot_h + 4))
            x_ticks.append('<text x="%.1f" y="%d" text-anchor="middle" font-size="10.5" fill="#6b7280">%s</text>' % (x, height - 10, html.escape(label)))
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="%s open issues over time" viewBox="0 0 %d %d" width="%d" height="%d">'
           '<rect width="%d" height="%d" fill="#ffffff"/>'
           '<g>%s%s</g><polygon points="%s" fill="#2563eb" opacity=".10"/>'
           '<polyline points="%s" fill="none" stroke="#2563eb" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>'
           '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#c9c9d1"/>'
           '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#c9c9d1"/>'
           '<text x="%d" y="%d" font-size="10.5" fill="#6b7280">open issues</text>'
           '<text x="%d" y="%d" text-anchor="end" font-size="10.5" fill="#6b7280">%s</text>'
           '</svg>') % (
               html.escape(report["project"]), width, height, width, height, width, height,
               "".join(grid), "".join(x_ticks), area, poly,
               left, top + plot_h, left + plot_w, top + plot_h,
               left, top, left, top + plot_h,
               left, top - 4, left + plot_w, height - 24,
               html.escape(report["as_of"]),
           )
    max_completed = max((d.get("completed", 0) for d in days), default=1) or 1
    tp_top = max_completed * 1.08
    tp_points = []
    for i, day in enumerate(days):
        x = left + plot_w * (i / max(1, len(days) - 1))
        y = top + plot_h * (1 - day.get("completed", 0) / tp_top)
        tp_points.append((x, y))
    tp_poly = " ".join("%.1f,%.1f" % point for point in tp_points)
    tp_area = ""
    if tp_points:
        tp_area = "%.1f,%.1f %s %.1f,%.1f" % (left, top + plot_h, tp_poly, left + plot_w, top + plot_h)
    tp_grid = []
    for step in range(5):
        value = tp_top * step / 4
        y = top + plot_h * (1 - value / tp_top)
        tp_grid.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e7e7ec" stroke-dasharray="2 5"/>' % (left, y, left + plot_w, y))
        tp_grid.append('<text x="%d" y="%.1f" text-anchor="end" font-size="10.5" fill="#6b7280">%d</text>' % (left - 8, y + 3.5, round(value)))
    tp_ticks = []
    if days:
        for idx in sorted({0, len(days)//5, 2*len(days)//5, 3*len(days)//5, 4*len(days)//5, len(days)-1}):
            day = days[idx]
            x = left + plot_w * (idx / max(1, len(days) - 1))
            label = day["date"][5:]
            tp_ticks.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="#c9c9d1"/>' % (x, top + plot_h, x, top + plot_h + 4))
            tp_ticks.append('<text x="%.1f" y="%d" text-anchor="middle" font-size="10.5" fill="#6b7280">%s</text>' % (x, height - 10, html.escape(label)))
    svg_tp = ('<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="%s daily completed issues" viewBox="0 0 %d %d" width="%d" height="%d">'
           '<rect width="%d" height="%d" fill="#ffffff"/>'
           '<g>%s%s</g><polygon points="%s" fill="#059669" opacity=".10"/>'
           '<polyline points="%s" fill="none" stroke="#059669" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>'
           '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#c9c9d1"/>'
           '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#c9c9d1"/>'
           '<text x="%d" y="%d" font-size="10.5" fill="#6b7280">completed / day</text>'
           '<text x="%d" y="%d" text-anchor="end" font-size="10.5" fill="#6b7280">%s</text>'
           '</svg>') % (
               html.escape(report["project"]), width, height, width, height, width, height,
               "".join(tp_grid), "".join(tp_ticks), tp_area, tp_poly,
               left, top + plot_h, left + plot_w, top + plot_h,
               left, top, left, top + plot_h,
               left, top - 4, left + plot_w, height - 24,
               html.escape(report["as_of"]),
           )
    pngs = []
    for svg_text in (svg, svg_tp):
        try:
            rendered = subprocess.run(["rsvg-convert", "-f", "png"], input=svg_text.encode("utf-8"),
                                      capture_output=True, timeout=12)
            if rendered.returncode == 0 and rendered.stdout:
                pngs.append(base64.b64encode(rendered.stdout).decode("ascii"))
        except Exception:
            pass
    grouped = report.get("grouped") or {}
    group_rows = "".join('<tr><td>%s</td><td style="text-align:right">%d</td></tr>' % (html.escape(str(k)), v) for k, v in sorted(grouped.items(), key=lambda item: (-item[1], str(item[0]))))
    config_rows = "".join('<tr><td>%s</td><td><code>%s</code></td></tr>' % (html.escape(k), html.escape(str(v))) for k, v in (
        ("book", report["book"]), ("project", report["project"]), ("timezone", report["timezone"]),
        ("start", report["start"]), ("end", report["end"]), ("as-of", report["as_of"]),
        ("group by", report["group_by"]), ("status", report["status_filter"]),
        ("query", report["query"]), ("input revision", report["input_revision"]),
        ("run id", report["run_id"]),
    ))
    raw = html.escape(json.dumps(report, indent=2, sort_keys=True))
    kpis = [
        ("Open at as-of", counts["open_at_as_of"], "issues"),
        ("Scope added", counts["scope_added_in_window"], "in window"),
        ("Completed", counts["completed_in_window"], "in window"),
        ("Reopened", counts["reopened_current_state"], "current state"),
        ("Missing created event", counts["missing_created_event"], "historical coverage"),
    ]
    cards = "".join('<div style="flex:1 1 112px;min-width:112px;padding:9px 10px;border:1px solid #e6e6eb;border-radius:8px;background:#ffffff"><div style="font-size:10.5px;color:#6b7280">%s</div><div style="font-size:23px;font-weight:600;letter-spacing:-.03em;line-height:1.15;color:#1b1b20">%s</div><div style="font-size:10px;color:#6b7280">%s</div></div>' % (html.escape(label), value, html.escape(hint)) for label, value, hint in kpis)
    html_text = ('<div style="font:13px/1.45 ui-sans-serif,system-ui,-apple-system,\"Segoe UI\",sans-serif;color:#1b1b20">'
        '<div style="display:flex;flex-wrap:wrap;gap:8px;margin:2px 0 8px">%s</div>'
        '<div style="font-size:11px;color:#6b7280;margin:2px 0 10px">Historical gap: reopen timestamps are not recorded; reopened rows are counted from current status. Missing created events are reported separately.</div>'
        '<div style="flex:0 1 240px;min-width:180px;margin-bottom:10px"><table style="border-collapse:collapse;width:100%%;font-size:11.5px"><caption style="caption-side:top;text-align:left;color:#6b7280;font-size:10.5px;padding-bottom:4px">Grouped by %s</caption><thead><tr><th style="text-align:left;border-bottom:1px solid #e6e6eb;padding:3px 5px">group</th><th style="text-align:right;border-bottom:1px solid #e6e6eb;padding:3px 5px">issues</th></tr></thead><tbody>%s</tbody></table></div>'
        '<details style="margin-top:8px;border-top:1px solid #e6e6eb;padding-top:8px"><summary style="cursor:pointer;color:#6b7280;font-size:11px">Configuration, provenance, and raw JSON</summary>'
        '<table style="border-collapse:collapse;width:100%%;font-size:11px;margin:8px 0"><tbody>%s</tbody></table>'
        '<div style="font-size:10.5px;color:#6b7280;margin:6px 0">Coverage: first event %s, last event %s. %s</div>'
        '<pre style="max-height:260px;overflow:auto;font-size:10.5px;background:#f5f5f5;padding:8px;border-radius:6px">%s</pre>'
        '</details></div>') % (
            cards, html.escape(report["group_by"]), group_rows,
            config_rows, html.escape(str(report["coverage"].get("first_event"))),
            html.escape(str(report["coverage"].get("last_event"))), html.escape(str(report["coverage"].get("note"))), raw,
        )
    summary = ("FPL Scrum — %s\n"
               "issues %d · open at as-of %d · scope added %d · completed %d · reopened %d · missing created event %d\n"
               "as-of %s · run %s") % (
        report["project"], counts["issues"], counts["open_at_as_of"], counts["scope_added_in_window"],
        counts["completed_in_window"], counts["reopened_current_state"], counts["missing_created_event"],
        report["as_of"], report["run_id"])
    return html_text, summary, pngs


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
            html_report, summary, pngs = render(report)
            metadata = {"scrum": {"run_id": report["run_id"],
                                  "source_sha256": report["source_sha256"],
                                  "input_revision": report["input_revision"]}}
            if not silent:
                self.send_response(self.iopub_socket, "display_data", {
                    "data": {"text/html": html_report}, "metadata": metadata,
                })
                for png_b64 in pngs:
                    self.send_response(self.iopub_socket, "display_data", {
                        "data": {"image/png": png_b64}, "metadata": metadata,
                    })
                self.send_response(self.iopub_socket, "execute_result", {
                    "execution_count": self.execution_count,
                    "data": {"text/plain": summary}, "metadata": metadata,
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
