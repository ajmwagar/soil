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
PROJECT_CATALOG_PATHS = [
    Path(item).expanduser() for item in os.environ.get(
        "HYSTERESIS_PROJECT_CATALOGS",
        os.pathsep.join([
            "/home/ajmwagar/swiss-watch/model-project-fixture-verk-social-1/project.json",
            "/home/ajmwagar/swiss-watch/model-project-fixture-verk-social-1/model-project.json",
        ]),
    ).split(os.pathsep) if item
]
PROJECT_ALIASES = {"social-1": "verk-social-1"}
PROJECT_PARENTS = {"verk-social-1": "verk"}
CACHE_TTL_MS = int(os.environ.get("HYSTERESIS_CACHE_TTL_MS", "15000"))
PAGE_LIMIT = int(os.environ.get("HYSTERESIS_PAGE_LIMIT", "4096"))
MAX_PAGES = int(os.environ.get("HYSTERESIS_MAX_PAGES", "20"))
STATUS_ORDER = ("open", "review", "blocked", "in_progress", "deferred", "closed")

DESKTOP = re.compile(r'^\s*\(hysteresis/desktop\s+"([^"]+)"\)\s*$')
PROJECT = re.compile(r'^\s*\(hysteresis/project\s+"([^"]+)"\)\s*$')
TREE = re.compile(r'^\s*\(hysteresis/tree\s+"([^"]+)"\)\s*$')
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


def scan_page(cursor=None, limit=PAGE_LIMIT, records_root=None, records_book=None, collection=""):
    source = '(println (json-encode (soil:records/scan %s %s %d)))\n' % (
        json.dumps(collection), json.dumps(cursor) if cursor else "nil", limit)
    fd, path = tempfile.mkstemp(suffix=".soil")
    try:
        os.write(fd, source.encode("utf-8"))
        os.close(fd)
        result = subprocess.run(
            [SOIL_REPL, "--prelude", SOIL_PRELUDE, "--load", SOIL_RECORDS_BINDING,
             "--records-root", records_root or RECORDS_ROOT,
             "--book", records_book or RECORDS_BOOK, "--source", path],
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


def load_project_catalog():
    """Read the canonical Mycelium project projection if present.

    The existing Social-1 preset is a project/workspace record, not a
    ``marbles.project@1`` row. It is read from the explicit project catalog
    paths and stays marked ``live: false`` until an owner publishes a live
    project record. Nothing is inferred from issue title text.
    """
    records = {}
    sources = []
    errors = []
    for path in PROJECT_CATALOG_PATHS:
        if not path.exists():
            errors.append({"path": str(path), "error": "missing"})
            continue
        try:
            data = json.loads(path.read_text())
        except Exception as error:
            errors.append({"path": str(path), "error": str(error)})
            continue
        sources.append(str(path))
        if isinstance(data.get("projects"), list):
            for item in data["projects"]:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                pid = str(item["id"])
                record = records.setdefault(pid, {"id": pid, "live": False, "sources": []})
                record.update({k: v for k, v in item.items() if k not in ("id", "resources")})
                record["resources"] = item.get("resources") or record.get("resources") or []
                record["sources"].append(str(path))
        if data.get("project_id"):
            pid = str(data["project_id"])
            record = records.setdefault(pid, {"id": pid, "live": False, "sources": []})
            record.update({k: v for k, v in data.items() if k != "project_id"})
            record["sources"].append(str(path))
    for pid, parent in PROJECT_PARENTS.items():
        if pid in records:
            records[pid]["parent"] = parent
    for record in records.values():
        record.setdefault("parent", None)
        record.setdefault("live", False)
    return {"projects": records, "sources": sources, "errors": errors}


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
        "project_catalog": load_project_catalog(),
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


def resolve_project(snap, requested):
    key = requested.strip().lower()
    exact = PROJECT_ALIASES.get(key, requested.strip())
    catalog = (snap.get("project_catalog") or {}).get("projects") or {}
    record = catalog.get(exact)
    if record is None:
        for pid, item in catalog.items():
            if pid.lower() == key or str(item.get("name") or "").lower() == key:
                exact, record = pid, item
                break
    if record is None and exact in snap.get("projects", {}):
        record = {"id": exact, "live": True, "parent": PROJECT_PARENTS.get(exact), "sources": ["marbles.project@1"]}
    return {"requested": requested, "id": exact, "record": record, "parent": (record or {}).get("parent") if record else PROJECT_PARENTS.get(exact)}


def child_issue_ids(record):
    tasks = (record or {}).get("marble_tasks") or {}
    values = []
    if isinstance(tasks, dict):
        values = [str(v) for v in tasks.values() if v]
    elif isinstance(tasks, list):
        values = [str(v) for v in tasks if v]
    return sorted(set(values))


def tree_spec(snap):
    catalog = (snap.get("project_catalog") or {}).get("projects") or {}
    child = resolve_project(snap, "Social-1")
    parent_id = child.get("parent") or "verk"
    parent = snap.get("projects", {}).get(parent_id)
    child_ids = child_issue_ids(child.get("record"))
    child_issues = [row for row in snap["issues"] if str(row.get("id")) in set(child_ids)]
    child_counts = {status: 0 for status in STATUS_ORDER}
    for row in child_issues:
        status = str(row.get("status") or "(none)")
        child_counts[status] = child_counts.get(status, 0) + 1
    points = [
        {"x": 0, "y": parent["total"] if parent else 0, "id": parent_id, "label": parent_id + " rollup"},
        {"x": 1, "y": len(child_issues), "id": child["id"], "label": child["id"] + " exact tasks"},
    ]
    table = [
        {"id": "root:fpl", "label": "FPL Desktop", "series": "tree", "x": snap["desktop"], "y": "root"},
        {"id": "parent:" + parent_id, "label": "  Verk", "series": "parent", "x": parent["total"] if parent else 0,
         "y": "rollup · %d issues" % (parent["total"] if parent else 0)},
        {"id": "child:" + child["id"], "label": "    Social-1", "series": "child", "x": len(child_issues),
         "y": "exact id %s · project record %s" % (child["id"], "available" if child["record"] else "unavailable")},
    ]
    if child["record"]:
        table.append({"id": "child-record", "label": "    project preset", "series": "provenance",
                      "x": "live" if child["record"].get("live") else "fixture-only",
                      "y": ", ".join(child["record"].get("sources") or [])})
        if child_ids:
            found = sorted({str(row.get("id")) for row in child_issues})
            missing = sorted(set(child_ids) - set(found))
            table.append({"id": "child-tasks", "label": "    exact Marbles IDs", "series": "linkage",
                          "x": "%d/%d found" % (len(found), len(child_ids)),
                          "y": "missing: " + (", ".join(missing) if missing else "none")})
        for status in STATUS_ORDER:
            table.append({"id": "child-status:" + status, "label": "      " + status, "series": "child",
                          "x": child_counts.get(status, 0), "y": "child-specific"})
        if parent:
            for status in STATUS_ORDER:
                table.append({"id": "parent-status:" + status, "label": "    verk " + status,
                              "series": "parent", "x": parent["counts"].get(status, 0), "y": "parent rollup"})
    else:
        table.append({"id": "gap", "label": "    exact gap", "series": "unavailable",
                      "x": "no project catalog entry", "y": "requested Social-1 / " + child["id"]})
    return {
        "schema": "soil.mu.plot.v1",
        "kind": "bars",
        "title": "FPL → Verk → Social-1",
        "source": source_text(snap, "project tree; parent verk rollup vs exact child identity %s; project catalog %s; no keyword ownership" % (child["id"], ", ".join((snap.get("project_catalog") or {}).get("sources") or ["unavailable"]))),
        "x-label": "scope",
        "y-label": "issues",
        "legend": True,
        "series": [{"name": "parent vs exact child tasks", "color": "#2f6fed", "points": points}],
        "table": table,
    }


def project_detail_spec(snap, requested):
    resolved = resolve_project(snap, requested)
    child_id = resolved["id"]
    record = resolved["record"]
    parent_id = resolved["parent"]
    parent = snap.get("projects", {}).get(parent_id)
    child_ids = child_issue_ids(record)
    child_issues = [row for row in snap["issues"] if str(row.get("id")) in set(child_ids)]
    child_counts = {status: 0 for status in STATUS_ORDER}
    for row in child_issues:
        status = str(row.get("status") or "(none)")
        child_counts[status] = child_counts.get(status, 0) + 1
    points = []
    for i, status in enumerate(STATUS_ORDER):
        points.append({"x": i, "y": child_counts.get(status, 0), "id": status, "label": status})
    table = [
        {"id": "requested:" + requested, "label": "Social-1 → " + child_id,
         "series": "requested child", "x": "available" if record else "unavailable",
         "y": "exact project identity" if record else "no project catalog entry"},
        {"id": "child-record", "label": child_id, "series": "project record",
         "x": "live" if record and record.get("live") else "fixture-only",
         "y": ", ".join(record.get("sources") or []) if record else "none"},
        {"id": "parent:" + (parent_id or "?"), "label": parent_id or "parent unavailable",
         "series": "parent rollup", "x": parent["total"] if parent else 0,
         "y": "all issues in parent" if parent else "no parent project"},
        {"id": "child-tasks", "label": "exact Marbles IDs", "series": "child-specific",
         "x": "%d/%d found" % (len({str(r.get("id")) for r in child_issues}), len(child_ids)),
         "y": "missing: " + (", ".join(sorted(set(child_ids) - {str(r.get("id")) for r in child_issues})) or "none")},
    ]
    if record and record.get("dataset"):
        dataset = record["dataset"]
        table.append({"id": "dataset", "label": "dataset", "series": "provenance",
                      "x": dataset.get("revision") or "?",
                      "y": dataset.get("manifest") or "not materialized"})
    for status in STATUS_ORDER:
        table.append({"id": "child-status:" + status, "label": status, "series": child_id + " exact",
                      "x": child_counts.get(status, 0), "y": "child-specific"})
    if parent:
        for status in STATUS_ORDER:
            table.append({"id": "parent-status:" + status, "label": status, "series": parent_id + " rollup",
                          "x": parent["counts"].get(status, 0), "y": "parent, not child ownership"})
    table.append({"id": "meta:read", "label": "source read", "series": "freshness",
                  "x": snap["freshness"]["read_at"], "y": "revision %s" % snap["revision"]})
    title = "%s · %s" % (requested, "selected child dashboard" if record else "exact project identity unavailable")
    return {
        "schema": "soil.mu.plot.v1",
        "kind": "bars",
        "title": title,
        "source": source_text(snap, "requested %s -> exact child %s; project record %s; parent %s; child-specific IDs only; no keyword ownership" % (requested, child_id, "fixture-only" if record and not record.get("live") else ("live" if record else "missing"), parent_id or "unavailable")),
        "x-label": "child status",
        "y-label": "issues",
        "legend": True,
        "series": [{"name": child_id + " exact task status", "color": "#d97706", "points": points}],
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


AGENTS_RECORDS_ROOTS = [item for item in os.environ.get(
    "HYSTERESIS_AGENTS_RECORDS_ROOTS",
    os.environ.get("HYSTERESIS_AGENTS_RECORDS_ROOT", "") or
    os.pathsep.join([
        "/home/ajmwagar/.local/share/theseus/desktops-fpl-directors/fpl/records",
        "/home/ajmwagar/.local/share/theseus/records",
    ]),
).split(os.pathsep) if item]
AGENTS_RECORDS_BOOK = os.environ.get("HYSTERESIS_AGENTS_RECORDS_BOOK", "soil")


def agent_snapshot():
    """Read the actual Theseus Director/worker records read-only.

    This is a separate records handle/book from Marbles; the source is always
    named. If the host/root/book is unavailable the result is an explicit
    unavailable state, never a fixture roster.
    """
    now_ms = int(time.time() * 1000)
    errors = []
    for root in AGENTS_RECORDS_ROOTS:
        entries = []
        cursor = None
        pages = 0
        try:
            while pages < MAX_PAGES:
                result = scan_page(cursor, PAGE_LIMIT, root, AGENTS_RECORDS_BOOK, "theseus:agents")
                pages += 1
                if not isinstance(result, list) or len(result) != 2 or result[0] != "ok":
                    raise RuntimeError("agent records scan failed: " + json.dumps(result)[:1200])
                page = result[1]
                entries.extend(page.get("entries") or [])
                cursor = page.get("next")
                if not cursor:
                    break
            agents = []
            for entry in entries:
                if entry.get("schema") != "theseus.agent.v1":
                    continue
                fields = body(entry)
                agents.append({
                    "id": (entry.get("key") or {}).get("id"),
                    "name": fields.get("name") or (entry.get("key") or {}).get("id"),
                    "parent": fields.get("parent"),
                    "status": fields.get("status") or "unknown",
                    "task": fields.get("task") or "",
                    "job": fields.get("job") or "",
                    "conversation": fields.get("conversation") or "",
                    "updated_ms": fields.get("updated") or entry.get("updated-at-ms") or 0,
                    "revision": entry.get("revision"),
                })
            if not agents:
                errors.append("no theseus.agent.v1 records observed in %s" % root)
                continue
            agents.sort(key=lambda row: (-(row.get("updated_ms") or 0), str(row.get("name") or "")))
            counts = {}
            for row in agents:
                counts[row["status"]] = counts.get(row["status"], 0) + 1
            revision = max([row.get("updated_ms") or 0 for row in agents] + [0])
            return {
                "state": "ok",
                "source": "soil:records/scan theseus:agents · %s · %s · theseus.agent.v1" % (AGENTS_RECORDS_BOOK, root),
                "read_at": iso_ms(now_ms),
                "revision": revision,
                "pages": pages,
                "counts": counts,
                "total": len(agents),
                "agents": agents,
            }
        except Exception as error:
            errors.append("%s: %s" % (root, error))
    return {"state": "unavailable", "detail": "; ".join(errors) or "no agent records root",
            "source": "soil:records/scan theseus:agents · %s · %s" % (AGENTS_RECORDS_BOOK, os.pathsep.join(AGENTS_RECORDS_ROOTS)),
            "read_at": iso_ms(now_ms), "agents": [], "pages": 0}


def agent_spec(agents=None):
    snap = agents or agent_snapshot()
    if snap.get("state") != "ok":
        return {
            "schema": "soil.mu.status_list.v1",
            "kind": "status_list",
            "title": "FPL · Directors and workers",
            "source": snap.get("source", "soil:records agent observation"),
            "nodes": [],
            "data": {"state": "no_data", "detail": "Agent records unavailable: %s" % snap.get("detail", "unknown")},
        }
    status_tone = {"done": "good", "completed": "good", "running": "warning", "active": "warning",
                   "failed": "critical", "error": "critical", "blocked": "critical"}
    nodes = []
    for row in snap.get("agents", [])[:24]:
        status = row.get("status") or "unknown"
        detail_bits = [status]
        if row.get("parent"):
            detail_bits.append("director " + str(row["parent"]))
        if row.get("task"):
            detail_bits.append("task " + str(row["task"]))
        if row.get("updated_ms"):
            detail_bits.append("updated " + (iso_ms(row["updated_ms"]) or str(row["updated_ms"])))
        nodes.append({
            "label": row.get("name") or row.get("id") or "unnamed agent",
            "state": status_tone.get(status, "neutral"),
            "detail": " · ".join(detail_bits),
        })
    counts = snap.get("counts") or {}
    summary = ", ".join("%s %d" % (key, counts[key]) for key in sorted(counts))
    return {
        "schema": "soil.mu.status_list.v1",
        "kind": "status_list",
        "title": "FPL · Directors and workers",
        "source": "%s · %d observed agents (%s) · read %s · revision %s" % (
            snap.get("source"), snap.get("total", 0), summary,
            snap.get("read_at"), snap.get("revision")),
        "nodes": nodes,
        "data": {"state": "ok", "source": snap.get("source")},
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
            match = TREE.match(source)
            if match:
                desktop = match.group(1)
                if desktop not in AUTHORIZED_DESKTOPS:
                    return self._fail("HysteresisScopeDenied", "desktop %r is not authorized" % desktop, silent)
                snap = snapshot()
                spec = tree_spec(snap)
            else:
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
                                              "use (hysteresis/tree \"fpl\"), (hysteresis/desktop \"fpl\"), (hysteresis/project \"verk-social-1\"), (hysteresis/activity \"fpl\" 14), or (hysteresis/refresh)",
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
