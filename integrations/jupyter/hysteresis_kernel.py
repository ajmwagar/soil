#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Read-only Hysteresis Desktop/Project projection for Journals.

The only data access is the existing ``soil:records/scan`` WIT call against the
authorized FPL Marbles book. The kernel pages the scan cursor, computes a bounded
projection, and returns a typed ``soil.mu.plot.v1`` spec to the canonical Mu
Present renderer. It never writes records, starts images, or evaluates arbitrary
notebook source.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

try:
    from ipykernel.kernelbase import Kernel
except ImportError:  # pragma: no cover
    raise

from mu_present import MU_RENDERER_VERSION, MuPresent

IMAGE_ID = os.environ.get("HYSTERESIS_IMAGE_ID", "journals-hysteresis")
IMAGE_SOCKET = os.environ.get("HYSTERESIS_IMAGE_SOCKET", "/home/ajmwagar/tmp/loam-records-1209/loamd.sock")
LOAMD = os.environ.get("LOAMD_BIN", "/tmp/loamd-live")
RECORDS_ROOT = os.environ.get("HYSTERESIS_RECORDS_ROOT", "/home/ajmwagar/.local/share/fungos/records")
RECORDS_BOOK = os.environ.get("HYSTERESIS_RECORDS_BOOK", "fpl/avery/marbles")
SOIL_REPL = os.environ.get("HYSTERESIS_SOIL_REPL", "/home/ajmwagar/work/soil-cas-control/target/release/soil-repl")
SOIL_PRELUDE = os.environ.get("HYSTERESIS_SOIL_PRELUDE", "/home/ajmwagar/src/fungOS/soil/crates/soil-lang/stdlib/prelude.soil")
SOIL_RECORDS_BINDING = os.environ.get("HYSTERESIS_SOIL_RECORDS_BINDING", "/home/ajmwagar/src/fungOS/soil/crates/soil-lang/bindings/soil-records.soil")
AUTHORIZED_DESKTOPS = {"fpl"}
CACHE_TTL_MS = int(os.environ.get("HYSTERESIS_CACHE_TTL_MS", "15000"))
PAGE_LIMIT = int(os.environ.get("HYSTERESIS_PAGE_LIMIT", "4096"))
MAX_PAGES = int(os.environ.get("HYSTERESIS_MAX_PAGES", "20"))
STATUS_ORDER = ("open", "review", "blocked", "in_progress", "deferred", "closed")

DESKTOP = re.compile(r'^\s*\(hysteresis/desktop\s+"([^"]+)"\)\s*$')
PROJECT = re.compile(r'^\s*\(hysteresis/project\s+"([^"]+)"\)\s*$')
ACTIVITY = re.compile(r'^\s*\(hysteresis/activity\s+"([^"]+)"\s+(\d+)\)\s*$')
REFRESH = re.compile(r'^\s*\(hysteresis/refresh\)\s*$')
PROJECT_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/@-]{0,127}$')

_CACHE = {"at_ms": 0, "snapshot": None, "error": None}
_LOCK = threading.Lock()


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


def scan_page(cursor=None, limit=PAGE_LIMIT):
    source = '(println (json-encode (soil:records/scan "" %s %d)))\n' % (
        json.dumps(cursor) if cursor else "nil", limit)
    fd, path = tempfile.mkstemp(suffix=".soil")
    try:
        os.write(fd, source.encode("utf-8"))
        os.close(fd)
        result = subprocess.run(
            [SOIL_REPL, "--prelude", SOIL_PRELUDE, "--load", SOIL_RECORDS_BINDING,
             "--records-root", RECORDS_ROOT, "--book", RECORDS_BOOK, "--source", path],
            capture_output=True, text=True, timeout=45,
            env={"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")},
        )
    finally:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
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


def iso_ms(value):
    if isinstance(value, (int, float)) and value > 0:
        return dt.datetime.fromtimestamp(value / 1000, tz=dt.timezone.utc).isoformat(timespec="seconds")
    return None


def scan_snapshot():
    now = int(time.time() * 1000)
    with _LOCK:
        if _CACHE["snapshot"] is not None and now - _CACHE["at_ms"] <= CACHE_TTL_MS:
            snap = dict(_CACHE["snapshot"])
            snap["cache_age_ms"] = now - _CACHE["at_ms"]
            snap["cached"] = True
            return snap
    entries = []
    cursor = None
    pages = 0
    while pages < MAX_PAGES:
        result = scan_page(cursor)
        pages += 1
        if not isinstance(result, list) or len(result) != 2 or result[0] != "ok":
            raise RuntimeError("records scan failed: " + json.dumps(result)[:2000])
        page = result[1]
        entries.extend(page.get("entries") or [])
        cursor = page.get("next")
        if not cursor:
            break
    projects = {}
    issues = []
    events = []
    dependencies = []
    for entry in entries:
        fields = body(entry)
        schema = entry.get("schema")
        if schema == "marbles.project@1":
            slug = fields.get("slug") or fields.get("prefix")
            if slug:
                projects[str(slug)] = fields
        elif schema == "marbles.issue@1":
            fields = dict(fields)
            fields["_revision"] = entry.get("revision")
            fields["_updated_ms"] = entry.get("updated-at-ms")
            issues.append(fields)
        elif schema == "marbles.marbles_event@1":
            events.append(fields)
        elif schema == "marbles.dependency@1":
            dependencies.append(fields)
    if not issues:
        raise RuntimeError("records scan returned no marbles.issue@1 records")
    project_ids = sorted(set(projects) | {str(row.get("project")) for row in issues if row.get("project")})
    by_project = {}
    for pid in project_ids:
        rows = [row for row in issues if str(row.get("project")) == pid]
        counts = {status: 0 for status in STATUS_ORDER}
        for row in rows:
            status = str(row.get("status") or "(none)")
            counts[status] = counts.get(status, 0) + 1
        by_project[pid] = {
            "id": pid,
            "record": projects.get(pid),
            "total": len(rows),
            "counts": counts,
            "last_issue_update_ms": max((row.get("updated_at") or 0 for row in rows), default=0),
            "last_event_ms": max((e.get("ts") or 0 for e in events if e.get("issue_id") in {r.get("id") for r in rows}), default=0),
        }
    now_ms = int(time.time() * 1000)
    revision = max([row.get("updated_at") or 0 for row in issues] + [e.get("ts") or 0 for e in events] + [0])
    return {
        "desktop": "fpl",
        "book": RECORDS_BOOK,
        "records_root": RECORDS_ROOT,
        "read_at_ms": now_ms,
        "cache_age_ms": 0,
        "cached": False,
        "pages": pages,
        "entries": len(entries),
        "revision": revision,
        "freshness": {
            "read_at": iso_ms(now_ms),
            "source_revision_ms": revision,
            "stale_after_ms": CACHE_TTL_MS,
            "note": "explicit manual reread after the cache TTL; no background polling in this kernel",
        },
        "projects": by_project,
        "project_ids": project_ids,
        "issues": issues,
        "events": events,
        "dependencies": dependencies,
        "image": image_status(),
    }


def snapshot():
    snap = scan_snapshot()
    with _LOCK:
        if not snap.get("cached"):
            _CACHE.update(at_ms=snap["read_at_ms"], snapshot=snap, error=None)
    return snap


def source_text(snap, suffix):
    return "soil:records/scan %s · read %s · revision %s · %s" % (
        snap["book"], snap["freshness"]["read_at"], snap["revision"], suffix)


def project_table_rows(snap):
    rows = [{
        "id": "meta:read", "label": "source read",
        "series": "freshness", "x": snap["freshness"]["read_at"],
        "y": "%d records · %d pages" % (snap["entries"], snap["pages"]),
    }]
    for pid in snap["project_ids"]:
        item = snap["projects"][pid]
        counts = item["counts"]
        rows.append({
            "id": pid, "label": pid, "series": "project",
            "x": item["total"],
            "y": "open %d · review %d · blocked %d · closed %d" % (
                counts.get("open", 0), counts.get("review", 0),
                counts.get("blocked", 0), counts.get("closed", 0)),
        })
    return rows


def desktop_spec(snap):
    ranked = sorted(snap["projects"].values(), key=lambda item: (-item["total"], item["id"]))
    top = ranked[:12]
    points = [{"x": i, "y": item["total"], "id": item["id"], "label": item["id"]} for i, item in enumerate(top)]
    return {
        "schema": "soil.mu.plot.v1",
        "kind": "bars",
        "title": "FPL Desktop · Marbles projects",
        "source": source_text(snap, "Desktop fpl; %d canonical project IDs; grouped by Marbles project field" % len(snap["project_ids"])),
        "x-label": "top projects",
        "y-label": "issues",
        "legend": True,
        "series": [{"name": "total issues", "color": "#2f6fed", "points": points}],
        "table": project_table_rows(snap),
    }


def project_detail_spec(snap, requested):
    needle = requested.lower()
    matches = [row for row in snap["issues"]
               if needle in (str(row.get("title") or "") + " " + str(row.get("description") or "")).lower()]
    record = next((snap["projects"][pid] for pid in snap["project_ids"]
                   if pid.lower() == needle or str((snap["projects"][pid].get("record") or {}).get("slug") or "").lower() == needle), None)
    related_ids = sorted({str(row.get("project")) for row in matches if row.get("project")})
    nearest = next((pid for pid in ("verk", "mycelium", "mycelium-program") if pid in snap["projects"]), None)
    detail = snap["projects"].get(nearest) if nearest else None
    points = []
    if detail:
        for i, status in enumerate(STATUS_ORDER):
            points.append({"x": i, "y": detail["counts"].get(status, 0), "id": status, "label": status})
    table = [{
        "id": "requested:" + requested, "label": requested, "series": "requested project",
        "x": "available" if record else "unavailable",
        "y": "canonical marbles.project@1" if record else "no marbles.project@1 record",
    }]
    if nearest:
        table.append({
            "id": "nearest:" + nearest, "label": nearest, "series": "nearest canonical project",
            "x": detail["total"], "y": "open %d · blocked %d" % (
                detail["counts"].get("open", 0), detail["counts"].get("blocked", 0)),
        })
    table.append({
        "id": "matches", "label": "title/description matches", "series": requested,
        "x": len(matches), "y": "related project IDs: " + (", ".join(related_ids) if related_ids else "none"),
    })
    if detail:
        for status in STATUS_ORDER:
            table.append({
                "id": "status:" + status, "label": status, "series": nearest,
                "x": detail["counts"].get(status, 0), "y": "issues",
            })
    table.append({
        "id": "meta:read", "label": "source read", "series": "freshness",
        "x": snap["freshness"]["read_at"], "y": "revision %s" % snap["revision"],
    })
    title = "%s · project record %s" % (requested, "available" if record else "unavailable")
    return {
        "schema": "soil.mu.plot.v1",
        "kind": "bars",
        "title": title,
        "source": source_text(snap, "requested %s; no canonical project record -> unavailable; related context joins Marbles issues" % requested),
        "x-label": "status" if detail else "requested",
        "y-label": "issues",
        "legend": True,
        "series": [{"name": (nearest + " related issues") if nearest else "no project record", "color": "#d97706", "points": points}],
        "table": table,
    }


def activity_spec(snap, days):
    end = dt.datetime.now(dt.timezone.utc).date()
    start = end - dt.timedelta(days=days - 1)
    buckets = {}
    for i in range(days):
        day = start + dt.timedelta(days=i)
        buckets[day.isoformat()] = {"created": 0, "closed": 0, "other": 0}
    for event in snap["events"]:
        ts = event.get("ts")
        if not isinstance(ts, (int, float)):
            continue
        day = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).date().isoformat()
        if day not in buckets:
            continue
        kind = str(event.get("event") or "other")
        buckets[day][kind if kind in ("created", "closed") else "other"] += 1
    labels = sorted(buckets)
    created = [{"x": i, "y": buckets[day]["created"]} for i, day in enumerate(labels)]
    closed = [{"x": i, "y": buckets[day]["closed"]} for i, day in enumerate(labels)]
    table = []
    for i, day in enumerate(labels):
        table.append({"id": "created:" + day, "label": day, "series": "created", "x": i, "y": buckets[day]["created"]})
        table.append({"id": "closed:" + day, "label": day, "series": "closed", "x": i, "y": buckets[day]["closed"]})
    return {
        "schema": "soil.mu.plot.v1",
        "kind": "line",
        "title": "FPL Desktop · Marbles activity · %dd" % days,
        "source": source_text(snap, "marbles.marbles_event@1 daily created/closed counts ending %s" % end.isoformat()),
        "x-label": "day",
        "y-label": "events",
        "legend": True,
        "series": [
            {"name": "created", "color": "#2f6fed", "points": created},
            {"name": "closed", "color": "#059669", "points": closed},
        ],
        "table": table,
    }


class HysteresisKernel(Kernel):
    implementation = "soil-hysteresis-readonly"
    implementation_version = "0.1.0"
    language = "soil"
    language_version = "0.1"
    language_info = {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil",
                     "codemirror_mode": {"name": "Common Lisp", "mime": "text/x-common-lisp"}}
    banner = "Soil Hysteresis · read-only FPL Desktop/Project projection"

    def _fail(self, name, value, silent):
        if not silent:
            self.send_response(self.iopub_socket, "error", {"ename": name, "evalue": value, "traceback": [value]})
        return {"status": "error", "execution_count": self.execution_count, "ename": name, "evalue": value, "traceback": [value]}

    def _display(self, spec, metadata):
        widget = MuPresent(spec=spec)
        self._mu_widget = widget
        self.send_response(self.iopub_socket, "display_data", {
            "data": {
                "application/vnd.jupyter.widget-view+json": {
                    "model_id": widget.model_id, "version_major": 2, "version_minor": 0,
                },
                "application/json": spec,
                "text/plain": "Mu %s: %s" % (spec.get("kind", "plot"), spec.get("title", "")),
            },
            "metadata": {"mu": {"renderer": "present-comm", "version": MU_RENDERER_VERSION, **metadata}},
        })

    def do_execute(self, code, silent, store_history=True, user_expressions=None, allow_stdin=False, **_):
        source = code.strip()
        try:
            if REFRESH.match(source):
                with _LOCK:
                    _CACHE.update(at_ms=0, snapshot=None, error=None)
                snap = snapshot()
                spec = {
                    "schema": "soil.mu.plot.v1", "kind": "bars",
                    "title": "FPL Desktop · source refreshed",
                    "source": source_text(snap, "manual refresh"),
                    "series": [],
                    "table": [{"id": "read", "label": "read at", "series": "freshness",
                               "x": snap["freshness"]["read_at"], "y": "revision %s" % snap["revision"]}],
                }
                if not silent:
                    self._display(spec, {"source_sha256": hashlib.sha256(source.encode()).hexdigest()})
                return {"status": "ok", "execution_count": self.execution_count, "payload": [], "user_expressions": {}}
            match = DESKTOP.match(source)
            if match:
                desktop = match.group(1)
                if desktop not in AUTHORIZED_DESKTOPS:
                    return self._fail("HysteresisScopeDenied", "desktop %r is not authorized" % desktop, silent)
                snap = snapshot()
                spec = desktop_spec(snap)
            else:
                match = PROJECT.match(source)
                if match:
                    requested = match.group(1)
                    if not PROJECT_NAME.match(requested):
                        return self._fail("HysteresisProjectDenied", "invalid project name", silent)
                    snap = snapshot()
                    spec = project_detail_spec(snap, requested)
                else:
                    match = ACTIVITY.match(source)
                    if not match:
                        return self._fail("HysteresisFormDenied",
                                          "use (hysteresis/desktop \"fpl\"), (hysteresis/project \"Social-1\"), (hysteresis/activity \"fpl\" 14), or (hysteresis/refresh)",
                                          silent)
                    desktop, days_text = match.group(1), match.group(2)
                    if desktop not in AUTHORIZED_DESKTOPS:
                        return self._fail("HysteresisScopeDenied", "desktop %r is not authorized" % desktop, silent)
                    days = int(days_text)
                    if days < 1 or days > 90:
                        return self._fail("HysteresisQueryDenied", "activity days must be 1..90", silent)
                    snap = snapshot()
                    spec = activity_spec(snap, days)
            if not silent:
                self._display(spec, {
                    "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
                    "book": snap["book"], "revision": snap["revision"],
                    "read_at": snap["freshness"]["read_at"], "cached": snap["cached"],
                })
            return {"status": "ok", "execution_count": self.execution_count, "payload": [], "user_expressions": {}}
        except Exception as error:
            return self._fail("HysteresisSourceError", "%s: %s" % (type(error).__name__, error), silent)

    def do_is_complete(self, code):
        return {"status": "complete"}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=HysteresisKernel)
