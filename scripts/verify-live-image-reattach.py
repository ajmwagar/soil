#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Execute the real LiveImage notebook cells against a disposable Loam image.

The shell wrapper starts an isolated loamd, then this script proves:
1. same-epoch reattach leaves the live definition readable (no replay);
2. a real image stop/start changes the epoch;
3. plain reattach refuses with a typed state-loss error;
4. explicit :accept-state-loss attaches with the notice and no replay;
5. the old definition is gone, as reported.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from jupyter_client import KernelManager

SCRATCH = Path(sys.argv[1])
REPO = Path(sys.argv[2])
KERNEL = sys.argv[3]
LOAMD = os.environ.get("LOAMD_BIN", "/tmp/loamd-live")
SOCKET = str(SCRATCH / "loamd.sock")
sys.path.insert(0, str(REPO / "integrations" / "jupyter"))
from loam_named_images import image_id_for  # noqa: E402

IMAGE_ID = image_id_for("journals/reattach-test", "fpl", "journals", "live-dev")
NOTEBOOK = REPO / "integrations/jupyter/journals/LiveImage.ipynb"


def _result_data(content):
    data = content.get("data") or {}
    if isinstance(data, dict) and isinstance(data.get("application/json"), dict):
        return data["application/json"]
    return data


def execute(client, source, timeout=45):
    msg_id = client.execute(source, store_history=True, allow_stdin=False)
    outputs, reply = [], None
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            msg = client.get_iopub_msg(timeout=0.5)
        except Exception:
            msg = None
        if msg is not None and msg.get("parent_header", {}).get("msg_id") == msg_id:
            kind, content = msg["msg_type"], msg["content"]
            if kind in ("execute_result", "display_data", "error", "stream"):
                outputs.append({"msg_type": kind, "content": content})
            if kind == "status" and content.get("execution_state") == "idle" and reply is not None:
                break
        if reply is None:
            try:
                candidate = client.get_shell_msg(timeout=0.05)
                if candidate.get("parent_header", {}).get("msg_id") == msg_id:
                    reply = candidate
            except Exception:
                pass
        if reply is not None and any(item["msg_type"] == "error" for item in outputs):
            break
    errors = [item for item in outputs if item["msg_type"] == "error"]
    results = [item for item in outputs if item["msg_type"] in ("execute_result", "display_data")]
    return {
        "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "status": reply.get("content", {}).get("status") if reply else "no-reply",
        "error": errors[0]["content"] if errors else None,
        "result": _result_data(results[-1]["content"]) if results else None,
        "outputs": len(outputs),
    }


def loamd(*args):
    result = subprocess.run([LOAMD, *args, "--socket", SOCKET],
                            capture_output=True, text=True, timeout=60)
    payload = json.loads(result.stdout)
    if not payload.get("ok"):
        raise SystemExit(payload.get("error") or "loamd failed")
    return payload


def main():
    document = json.loads(NOTEBOOK.read_text())
    cells = {cell.get("id"): "".join(cell.get("source", [])) for cell in document["cells"]}
    manager = KernelManager(kernel_name=KERNEL)
    manager.start_kernel(cwd=str(REPO))
    client = manager.client()
    client.start_channels()
    client.wait_for_ready(timeout=60)
    evidence = {"schema": "soil.journals.live-image-reattach.v1",
                "image": IMAGE_ID, "kernel": KERNEL, "steps": {}}
    try:
        for cell_id in ("live-status", "live-define-10"):
            evidence["steps"][cell_id] = execute(client, cells[cell_id])
            if evidence["steps"][cell_id]["error"]:
                raise SystemExit(f"{cell_id} failed: {evidence['steps'][cell_id]['error']}")
        before = execute(client, cells["live-reattach-same-epoch"])
        read_before = execute(client, cells["live-read-10"])
        evidence["steps"]["reattach_same_epoch"] = before
        evidence["steps"]["read_before_restart"] = read_before
        if before["error"] or read_before["error"]:
            raise SystemExit("same-epoch reattach was not clean")
        before_data = before["result"] or {}
        old_epoch = before_data.get("epoch")
        if not before_data.get("same_epoch") or before_data.get("state_loss"):
            raise SystemExit(f"same-epoch reattach reported unexpected state: {before_data}")
        if "10" not in json.dumps(read_before["result"]):
            raise SystemExit(f"definition did not survive same-epoch reattach: {read_before['result']}")

        loamd("image", "stop", IMAGE_ID)
        loamd("image", "start", str(SCRATCH / "spore"), "--id", IMAGE_ID, "--context", "live-dev")
        time.sleep(0.5)
        refused = execute(client, "(loam/image reattach)")
        evidence["steps"]["reattach_changed_epoch_refused"] = refused
        if refused["status"] != "error" or refused["error"].get("ename") != "LoamImageStateLoss":
            raise SystemExit(f"changed epoch did not produce typed state-loss: {refused}")
        accepted = execute(client, "(loam/image reattach :accept-state-loss)")
        evidence["steps"]["reattach_changed_epoch_accepted"] = accepted
        accepted_data = accepted["result"] or {}
        if accepted["error"]:
            raise SystemExit(f"explicit state-loss reattach failed: {accepted}")
        if accepted_data.get("same_epoch") is not False or accepted_data.get("state_loss") is not True:
            raise SystemExit(f"state-loss notice was not explicit: {accepted_data}")
        if accepted_data.get("replayed") is not False:
            raise SystemExit(f"state-loss reattach claimed replay: {accepted_data}")
        if accepted_data.get("previous_epoch") == accepted_data.get("epoch"):
            raise SystemExit("epoch did not change after restart")
        lost = execute(client, cells["live-read-10"])
        evidence["steps"]["read_after_restart"] = lost
        if lost["status"] != "error":
            raise SystemExit(f"old definition survived restart unexpectedly: {lost}")
        evidence["old_epoch"] = old_epoch
        evidence["new_epoch"] = accepted_data.get("epoch")
        evidence["status"] = "pass"
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)
    out = Path("/home/ajmwagar/artifacts/journals-reattach-symbolic-1211")
    out.mkdir(parents=True, exist_ok=True)
    path = out / "live-image-reattach-evidence.json"
    path.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    print(path)
    print(json.dumps({key: evidence.get(key) for key in
                      ("status", "image", "old_epoch", "new_epoch")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
