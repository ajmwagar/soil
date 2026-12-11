#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Non-destructive qualification of the deployed FPL Journals.

The runner uses the real Jupyter kernel protocol (jupyter_client), one fresh
kernel process per notebook. It never writes a notebook and never saves outputs
back into the user's root. Cells whose side effects have not been reviewed for a
qualification run are reported as blocked instead of executed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import sys
import time
import traceback
from datetime import datetime, timezone

from jupyter_client import KernelManager
from jupyter_client.kernelspec import KernelSpecManager

DEFAULT_ROOT = pathlib.Path("/home/ajmwagar/swiss-watch/jupyter-preview/root")
KSM = KernelSpecManager()

# Mutation-bearing experiments. They are qualified separately against a
# disposable fixture; running them here would advance shared image generation.
BLOCKED_NOTEBOOKS = {
    "loam-image-attach-1209.ipynb": "mutates the loam-dev image generation",
    "workbench/WorktreeImage.ipynb": "mutates journals/loam-worktree-a generation; dedicated fixture required",
}
BLOCKED_CELLS = {
    ("soil-live-oscillator-1209.ipynb", "b97efa09"): "unreviewed external wasi:webgpu host-call",
}
EXPECTED_ERRORS = {
    ("soil-playground-1209.ipynb", "0b13faed"): "deliberate unknown-function diagnostic",
    ("soil-playground-1209/soil-playground-1209.ipynb", "0b13faed"): "deliberate unknown-function diagnostic",
    ("soil-rich-playground-1209.ipynb", "bec62b47"): "deliberate unknown-function diagnostic",
    ("examples/soil/rich-playground/1.0.0/notebook.ipynb", "bec62b47"): "deliberate unknown-function diagnostic",
    ("workbench/LoamSession.ipynb", "loam-cell-5"): "documented unsupported arbitrary image repl command",
    ("workbench/RecordsReadonly.ipynb", "records-write-denied"): "documented read-only write refusal",
    ("workbench/RecordsReadonly.ipynb", "records-cross-read-denied"): "documented ACL cross-Desktop refusal",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def notebooks(root: pathlib.Path):
    # Navigation folders contain symlinks back to canonical notebooks. Test the
    # canonical file once, not the navigation alias.
    return [p for p in sorted(root.rglob("*.ipynb"))
            if ".ipynb_checkpoints" not in p.parts and not p.is_symlink()]


def start_kernel(name: str, cwd: pathlib.Path, timeout: float = 45.0):
    manager = KernelManager(kernel_name=name)
    started = time.time()
    manager.start_kernel(cwd=str(cwd), env=os.environ.copy())
    client = manager.client()
    client.start_channels()
    client.wait_for_ready(timeout=timeout)
    return manager, client, time.time() - started


def execute_cell(client, source: str, timeout: float):
    started = time.time()
    msg_id = client.execute(source, store_history=True, allow_stdin=False)
    outputs, reply, state = [], None, None
    deadline = time.time() + timeout
    while True:
        remaining = deadline - time.time()
        if remaining <= 0:
            raise TimeoutError(f"cell timed out after {timeout}s")
        msg = None
        try:
            msg = client.get_iopub_msg(timeout=min(0.5, remaining))
        except Exception:
            pass
        if msg is not None and msg.get("parent_header", {}).get("msg_id") == msg_id:
            kind, content = msg["msg_type"], msg["content"]
            if kind == "status":
                state = content.get("execution_state")
            elif kind in ("stream", "display_data", "execute_result", "error", "update_display_data"):
                outputs.append({"msg_type": kind, "content": content})
            if kind == "status" and state == "idle" and reply is not None:
                break
        if reply is None:
            try:
                candidate = client.get_shell_msg(timeout=0.05)
                if candidate.get("parent_header", {}).get("msg_id") == msg_id:
                    reply = candidate
            except Exception:
                pass
        if reply is not None and state == "idle":
            break

    safe = []
    for output in outputs:
        content = output["content"].copy()
        if "data" in content:
            data = {}
            for mime, value in content["data"].items():
                if mime in ("image/png", "image/jpeg", "application/pdf"):
                    data[mime] = {"mime": mime, "bytes_b64": len(value) if isinstance(value, str) else 0}
                else:
                    text = value if isinstance(value, str) else "".join(value) if isinstance(value, list) else str(value)
                    data[mime] = text[:4000]
            content["data"] = data
        if isinstance(content.get("text"), list):
            content["text"] = "".join(content["text"])[:4000]
        if "traceback" in content:
            content["traceback"] = [re.sub(r"\x1b\[[0-9;]*m", "", line) for line in content["traceback"]][:8]
        safe.append({"msg_type": output["msg_type"], "content": content})
    errors = [item for item in safe if item["msg_type"] == "error"]
    return {
        "duration_s": round(time.time() - started, 3),
        "status": reply.get("content", {}).get("status") if reply else "no-reply",
        "outputs": safe,
        "error": errors[0]["content"] if errors else None,
    }


def classify(root: pathlib.Path, rel: str, cell: dict):
    cid = cell.get("id")
    source = "".join(cell.get("source", [])).strip()
    if not source:
        return "skip", "empty code cell"
    if rel in BLOCKED_NOTEBOOKS:
        return "blocked", BLOCKED_NOTEBOOKS[rel]
    if (rel, cid) in BLOCKED_CELLS:
        return "blocked", BLOCKED_CELLS[(rel, cid)]
    if 'host-call "wasi:' in source:
        return "blocked", "unreviewed external capability call"
    return "run", None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=pathlib.Path, default=DEFAULT_ROOT)
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--cell-timeout", type=float, default=60.0)
    parser.add_argument("--json-out", type=pathlib.Path, default=None)
    args = parser.parse_args()
    root = args.root.resolve()
    report = {
        "schema": "soil.journals.qualification.v1",
        "started_at": now(),
        "root": str(root),
        "runtime": {},
        "notebooks": [],
    }
    try:
        import jupyter_client

        report["runtime"] = {
            "python": sys.version,
            "jupyter_client": jupyter_client.__version__,
            "kernelspecs": sorted(KSM.find_kernel_specs()),
        }
    except Exception as error:
        report["runtime"] = {"error": str(error)}

    files = notebooks(root)
    if args.only:
        files = [path for path in files if any(needle in str(path.relative_to(root)) for needle in args.only)]

    for notebook in files:
        rel = str(notebook.relative_to(root))
        entry = {"path": rel, "sha256": sha256_file(notebook), "size": notebook.stat().st_size, "cells": [], "started_at": now()}
        try:
            document = json.loads(notebook.read_text())
        except Exception as error:
            entry.update(status="invalid", error=str(error))
            report["notebooks"].append(entry)
            continue
        spec = document.get("metadata", {}).get("kernelspec", {})
        kernel = spec.get("name") or "python3"
        entry.update(kernel=kernel, display_name=spec.get("display_name"), journal_meta=document.get("metadata", {}).get("soil_journal"))
        if kernel not in KSM.find_kernel_specs():
            entry.update(status="blocked", error=f"kernelspec {kernel!r} is not installed")
            report["notebooks"].append(entry)
            continue
        manager = client = None
        try:
            manager, client, start_seconds = start_kernel(kernel, root)
            entry["kernel_start_s"] = round(start_seconds, 3)
            failed = blocked = False
            for index, cell in enumerate(document.get("cells", [])):
                if cell.get("cell_type") != "code":
                    continue
                cid = cell.get("id")
                source = "".join(cell.get("source", []))
                action, reason = classify(root, rel, cell)
                cell_entry = {
                    "index": index,
                    "cell_id": cid,
                    "action": action,
                    "reason": reason,
                    "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
                }
                if action == "skip":
                    cell_entry["status"] = "skipped"
                    entry["cells"].append(cell_entry)
                    continue
                if action == "blocked":
                    cell_entry["status"] = "blocked"
                    blocked = True
                    entry["cells"].append(cell_entry)
                    continue
                try:
                    result = execute_cell(client, source, args.cell_timeout)
                    cell_entry.update(result)
                    expected = (rel, cid) in EXPECTED_ERRORS
                    errored = result["status"] == "error" or result["error"] is not None
                    if errored and expected:
                        cell_entry.update(status="passed", expected_error=EXPECTED_ERRORS[(rel, cid)])
                    elif errored:
                        cell_entry["status"] = "failed"
                        failed = True
                    elif expected:
                        cell_entry.update(status="failed", expected_error_missing=EXPECTED_ERRORS[(rel, cid)])
                        failed = True
                    else:
                        cell_entry["status"] = "passed"
                except Exception as error:
                    cell_entry.update(status="failed", error={"ename": type(error).__name__, "evalue": str(error)})
                    failed = True
                    try:
                        client.stop_channels()
                        manager.shutdown_kernel(now=True)
                    except Exception:
                        pass
                    try:
                        manager, client, _ = start_kernel(kernel, root)
                        entry.setdefault("kernel_restarts", []).append({"after_cell": index, "reason": "cell exception"})
                    except Exception as restart_error:
                        cell_entry["restart_error"] = str(restart_error)
                        entry["cells"].append(cell_entry)
                        break
                entry["cells"].append(cell_entry)
            entry["status"] = "failed" if failed else "blocked" if blocked else "passed"
        except Exception as error:
            entry.update(status="blocked", error={"ename": type(error).__name__, "evalue": str(error), "traceback": traceback.format_exc()[-2000:]})
        finally:
            if client is not None:
                try:
                    client.stop_channels()
                except Exception:
                    pass
            if manager is not None:
                try:
                    manager.shutdown_kernel(now=True)
                except Exception:
                    pass
        entry["finished_at"] = now()
        entry["counts"] = {state: sum(1 for item in entry["cells"] if item.get("status") == state) for state in ("passed", "failed", "blocked", "skipped")}
        report["notebooks"].append(entry)
        print(f"{entry['status']:8} {rel} {entry.get('counts')}", flush=True)

    report["finished_at"] = now()
    report["summary"] = {state: sum(1 for item in report["notebooks"] if item.get("status") == state) for state in ("passed", "failed", "blocked", "invalid")}
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(f"report {args.json_out}")
    print(json.dumps(report["summary"], indent=2))
    return 0 if report["summary"].get("failed", 0) == 0 and report["summary"].get("invalid", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
