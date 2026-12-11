#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Bounded Soil REPL MCP provider over existing Loam live images.

One JSON request on stdin, one JSON answer on stdout. This is an existing
manifest provider (``mycelium.mcp.provider.v1``), not a second registry or
evaluator. It exposes only:

  images, attach, sessions, inspect, eval, detach

``inspect`` and ``eval`` call the existing ``loamd image eval`` closed
vocabulary. The only accepted commands are ``(inspect)``, ``(call)`` and
``(patch record-count N)``; there is no arbitrary Soil source, path, shell,
URL, or credential access. Named image/desktop authorization comes from the
existing owner policy and Loam image context principal/scopes. A provider
session is a bounded local lease with TTL; it never starts or stops an image.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

LOAMD = os.environ.get("SOIL_REPL_LOAMD", "/tmp/loamd-live")
SOCKET = os.environ.get("SOIL_REPL_SOCKET", "/tmp/image-picker-tests/loamd.sock")
POLICY = Path(os.environ.get("SOIL_REPL_POLICY", "/home/ajmwagar/swiss-watch/jupyter-preview/image-picker-policy.json"))
STATE = Path(os.environ.get("SOIL_REPL_STATE", "/tmp/soil-repl-mcp-state.json"))
DESKTOP = os.environ.get("SOIL_REPL_DESKTOP", "fpl")
LEASE_MS = int(os.environ.get("SOIL_REPL_LEASE_MS", "300000"))
SUBJECT = os.environ.get("MYCELIUM_MCP_SUBJECT", "")
PRINCIPAL = os.environ.get("MYCELIUM_MCP_PRINCIPAL", "") or SUBJECT
TENANT = os.environ.get("MYCELIUM_MCP_TENANT", "")
ALLOWED_SOURCE = re.compile(
    r"^\s*(?:\((?:inspect|call)\)|\(patch\s+record-count\s+[0-9]{1,7}\))\s*$"
)


class Refuse(RuntimeError):
    def __init__(self, message, kind="denied"):
        super().__init__(message)
        self.kind = kind


def refuse(message, kind="denied"):
    return {"ok": False, "payload": {"error": kind, "message": message}}


def ok(payload):
    return {"ok": True, "payload": payload}


def _policy():
    try:
        return json.loads(POLICY.read_text())
    except Exception as error:
        raise Refuse("image policy is unavailable", "unavailable") from error


def _desktop_for(args=None):
    requested = (args or {}).get("desktop")
    policy = _policy()
    username = SUBJECT.split("@", 1)[0]
    entry = policy.get("users", {}).get(SUBJECT) or policy.get("users", {}).get(username)
    desktop = entry.get("desktop") if isinstance(entry, dict) else policy.get("default_desktop")
    if not desktop:
        raise Refuse("desktop is not authorized")
    if requested and requested != desktop:
        raise Refuse("desktop is not authorized for this subject")
    return desktop


def _image_entry(image, desktop, allow_prod=False):
    policy = _policy()
    desk = policy.get("desktops", {}).get(desktop)
    if not isinstance(desk, dict):
        raise Refuse("desktop is not authorized")
    entry = policy.get("images", {}).get(image)
    if not isinstance(entry, dict) or image not in desk.get("allowed_images", []):
        raise Refuse("image is not authorized for this desktop")
    if "attach" not in entry.get("allowed_actions", []):
        raise Refuse("attach is not authorized for this image")
    if entry.get("environment") == "prod" and not (allow_prod and desk.get("allow_prod", False)):
        raise Refuse("production attach is denied by default")
    return entry


def _loamd(*args, timeout=20):
    try:
        result = subprocess.run(
            [LOAMD, *args, "--socket", SOCKET],
            capture_output=True, text=True, timeout=timeout,
        )
    except Exception as error:
        raise Refuse("Loam image API is unavailable", "unavailable") from error
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise Refuse("Loam image API returned no JSON", "unavailable")
    if not isinstance(payload, dict):
        raise Refuse("Loam image API returned an invalid answer", "unavailable")
    if not payload.get("ok"):
        raise Refuse(str(payload.get("error") or "Loam image API denied the request"))
    return payload.get("data") or {}


def _status(image):
    data = _loamd("image", "status", image)
    view = data.get("view", {}) if isinstance(data, dict) else {}
    runtime = data.get("runtime", {}) if isinstance(data, dict) else {}
    principal = view.get("principal_actor") or runtime.get("principal_actor")
    if not principal or principal != PRINCIPAL:
        raise Refuse("image principal does not match this subject")
    return view, runtime


def _image_summary(image, entry, allow_prod=False):
    _image_entry(image, _desktop_for(), allow_prod)
    view, runtime = _status(image)
    return {
        "id": image,
        "label": entry.get("label", image),
        "environment": entry.get("environment", "dev"),
        "context": entry.get("context", view.get("context")),
        "principal": view.get("principal_actor"),
        "scopes": runtime.get("scopes", []),
        "instance": runtime.get("instance"),
        "generation": runtime.get("generation"),
        "records_book": view.get("records_book"),
    }


@contextmanager
def _locked(exclusive=False):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    lock_path = STATE.with_suffix(STATE.suffix + ".lock")
    with open(lock_path, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {"sessions": {}}


def _save_state(state):
    temporary = STATE.with_suffix(STATE.suffix + ".tmp")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    os.chmod(temporary, 0o600)
    os.replace(temporary, STATE)


def _session(session_id, require_owner=True):
    now = int(time.time() * 1000)
    with _locked(False):
        state = _load_state()
    session = state.get("sessions", {}).get(str(session_id))
    if not isinstance(session, dict):
        raise Refuse("unknown provider session")
    if require_owner and session.get("subject") != SUBJECT:
        raise Refuse("provider session is not owned by this subject")
    if session.get("expires_at_ms", 0) <= now:
        raise Refuse("provider session lease expired")
    return session


def _typed(data):
    text = json.dumps(data, indent=2, sort_keys=True)
    descriptor = {
        "type": "presentation",
        "kind": "json",
        "mime": "application/json",
        "json": json.dumps(data, sort_keys=True),
    }
    return {
        "type": "repl-result",
        "value": data,
        "text": text,
        "presentation": descriptor,
        "text/plain": text,
        "application/json": data,
    }


def _eval_session(session, source):
    if not ALLOWED_SOURCE.match(source or ""):
        raise Refuse("only (inspect), (call), and (patch record-count N) are allowed")
    data = _loamd("image", "eval", session["image"], source.strip(), "--actor", session["actor"])
    if session["image"] not in _policy().get("images", {}):
        raise Refuse("image is not authorized")
    now = int(time.time() * 1000)
    with _locked(True):
        state = _load_state()
        current = state.get("sessions", {}).get(session["session_id"])
        if not isinstance(current, dict) or current.get("subject") != SUBJECT:
            raise Refuse("provider session is no longer owned by this subject")
        current["last_used_at_ms"] = now
        current["generation"] = data.get("generation", current.get("generation"))
        current["instance"] = data.get("instance", current.get("instance"))
        state["sessions"][session["session_id"]] = current
        _save_state(state)
    result = _typed(data)
    result.update({
        "session_id": session["session_id"],
        "image": session["image"],
        "generation": data.get("generation", session.get("generation")),
        "instance": data.get("instance", session.get("instance")),
    })
    return result


def images(args):
    desktop = _desktop_for(args)
    policy = _policy()
    allow_prod = args.get("allow_prod") is True
    items = []
    for image in policy.get("desktops", {}).get(desktop, {}).get("allowed_images", []):
        entry = policy.get("images", {}).get(image)
        if not isinstance(entry, dict):
            continue
        if entry.get("environment") == "prod" and not (
            allow_prod and policy["desktops"][desktop].get("allow_prod", False)
        ):
            continue
        try:
            items.append(_image_summary(image, entry, allow_prod))
        except Refuse:
            continue
    return {"desktop": desktop, "images": items}


def attach(args):
    desktop = _desktop_for(args)
    image = str(args.get("image") or "")
    if not image:
        raise Refuse("an image id is required", "invalid")
    entry = _image_entry(image, desktop, args.get("allow_prod") is True)
    view, runtime = _status(image)
    now = int(time.time() * 1000)
    session_id = secrets.token_hex(16)
    session = {
        "session_id": session_id,
        "subject": SUBJECT,
        "principal": PRINCIPAL,
        "tenant": TENANT,
        "desktop": desktop,
        "image": image,
        "context": entry.get("context", view.get("context")),
        "actor": PRINCIPAL,
        "created_at_ms": now,
        "last_used_at_ms": now,
        "expires_at_ms": now + LEASE_MS,
        "generation": runtime.get("generation"),
        "instance": runtime.get("instance"),
    }
    with _locked(True):
        state = _load_state()
        # One live lease per subject/image; replacing it invalidates the old id.
        for key, existing in list(state.get("sessions", {}).items()):
            if existing.get("subject") == SUBJECT and existing.get("image") == image:
                del state["sessions"][key]
        state.setdefault("sessions", {})[session_id] = session
        _save_state(state)
    return {
        "session_id": session_id,
        "lease_expires_at_ms": session["expires_at_ms"],
        "desktop": desktop,
        "image": image,
        "context": session["context"],
        "principal": PRINCIPAL,
        "generation": session["generation"],
        "instance": session["instance"],
        "scopes": runtime.get("scopes", []),
        "records_book": view.get("records_book"),
    }


def sessions(args):
    desktop = _desktop_for(args)
    now = int(time.time() * 1000)
    with _locked(False):
        state = _load_state()
    items = []
    for session in state.get("sessions", {}).values():
        if session.get("subject") != SUBJECT or session.get("desktop") != desktop:
            continue
        if session.get("expires_at_ms", 0) <= now:
            continue
        items.append({
            "session_id": session["session_id"],
            "image": session["image"],
            "context": session["context"],
            "generation": session.get("generation"),
            "instance": session.get("instance"),
            "lease_expires_at_ms": session["expires_at_ms"],
        })
    return {"desktop": desktop, "sessions": sorted(items, key=lambda item: item["session_id"])}


def inspect(args):
    session = _session(args.get("session_id"))
    return _eval_session(session, "(inspect)")


def eval_command(args):
    session = _session(args.get("session_id"))
    if args.get("image") and args.get("image") != session["image"]:
        raise Refuse("cross-image provider session is not allowed")
    return _eval_session(session, str(args.get("source") or ""))


def detach(args):
    session = _session(args.get("session_id"))
    with _locked(True):
        state = _load_state()
        state.get("sessions", {}).pop(session["session_id"], None)
        _save_state(state)
    return {"session_id": session["session_id"], "image": session["image"], "detached": True}


METHODS = {
    "images": images,
    "attach": attach,
    "sessions": sessions,
    "inspect": inspect,
    "eval": eval_command,
    "detach": detach,
}


def main():
    request = json.loads(sys.stdin.readline() or "{}")
    method = str(request.get("method") or "")
    args = request.get("payload")
    if not isinstance(args, dict):
        args = {}
    if method not in METHODS:
        reply = refuse("provider method is not declared", "unsupported")
    else:
        try:
            reply = ok(METHODS[method](args))
        except Refuse as error:
            reply = refuse(str(error), error.kind)
        except Exception as error:
            reply = refuse(type(error).__name__ + ": " + str(error), "invalid")
    sys.stdout.write(json.dumps(reply, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
