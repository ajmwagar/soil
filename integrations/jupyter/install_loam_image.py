#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Install per-image Jupyter kernelspecs that attach to existing Loam images.

The picker policy remains the desktop/image allowlist. This recipe only reads
the existing Loam image status, then writes a kernelspec bound to that image.
It does not start, stop, patch, or register an image, and it never copies image
credentials, records, or VFS roots into Jupyter.

Production images are refused unless both the policy says ``allow_prod`` and
the caller passes ``--allow-prod``. The installed kernel still defaults to
mutation-disabled.

Usage:
  python3 install_loam_image.py \
    --policy /home/ajmwagar/swiss-watch/jupyter-preview/image-picker-policy.json \
    --kernelspec-root /path/to/share/jupyter/kernels \
    --actor avery@fpl.dev \
    --socket /tmp/image-picker-tests/loamd.sock \
    --loamd /tmp/loamd-live
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def status_image(loamd, socket, image_id):
    result = subprocess.run(
        [loamd, "image", "status", image_id, "--socket", socket],
        capture_output=True, text=True, timeout=15,
    )
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        return None, (result.stderr or result.stdout or "no status JSON").strip()
    if not isinstance(payload, dict) or not payload.get("ok"):
        return None, str((payload or {}).get("error") or "image status failed")
    return payload.get("data") or {}, None


def atomic_write(path, data, mode):
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def image_entries(policy, desktop, image=None):
    desk = policy.get("desktops", {}).get(desktop)
    if not isinstance(desk, dict):
        raise SystemExit("desktop is not authorized by policy: %s" % desktop)
    allowed = desk.get("allowed_images", [])
    images = policy.get("images", {})
    selected = [image] if image else list(allowed)
    result = []
    for image_id in selected:
        if image_id not in allowed:
            raise SystemExit("image is not authorized for desktop %s: %s" % (desktop, image_id))
        entry = images.get(image_id)
        if not isinstance(entry, dict):
            raise SystemExit("image is missing from policy: %s" % image_id)
        if "attach" not in entry.get("allowed_actions", []):
            raise SystemExit("attach is not authorized for image: %s" % image_id)
        if entry.get("environment") == "prod" and not desk.get("allow_prod", False):
            raise SystemExit("production attach is denied by policy: %s" % image_id)
        result.append((image_id, entry))
    return desk, result


def install_one(image_id, entry, desktop, desk, actor, socket, loamd,
                kernelspec_root, allow_prod=False, allow_mutation=False, dry_run=False):
    if entry.get("environment") == "prod" and not allow_prod:
        return {"image": image_id, "status": "refused", "reason": "production attach denied by default"}
    data, error = status_image(loamd, socket, image_id)
    if error:
        return {"image": image_id, "status": "skipped", "reason": error}
    view = data.get("view", {}) if isinstance(data, dict) else {}
    runtime = data.get("runtime", {}) if isinstance(data, dict) else {}
    principal = view.get("principal_actor") or ""
    if principal and principal != actor:
        return {"image": image_id, "status": "refused", "reason": "image principal %s does not match actor %s" % (principal, actor)}
    spec = Path(kernelspec_root) / ("loam-" + image_id)
    env = {
        "LOAM_IMAGE_ID": image_id,
        "LOAM_IMAGE_ACTOR": actor,
        "LOAM_IMAGE_CONTEXT": entry.get("context", ""),
        "LOAM_IMAGE_SOCKET": socket,
        "LOAMD_BIN": loamd,
        "LOAM_IMAGE_DESKTOP": desktop,
        "LOAM_IMAGE_ALLOW_MUTATION": "1" if allow_mutation else "0",
    }
    label = entry.get("label") or ("Soil live image · " + image_id)
    if not label.startswith("Soil live image"):
        label = "Soil live image · " + label
    kernel = {
        "argv": [
            "python", "{resource_dir}/loam_image_launch.py", "-f", "{connection_file}",
        ],
        "display_name": label,
        "language": "soil",
        "env": env,
        "metadata": {
            "loam_image": {
                "id": image_id,
                "environment": entry.get("environment", "dev"),
                "context": entry.get("context", ""),
                "desktop": desktop,
                "production": entry.get("environment") == "prod",
            }
        },
    }
    result = {
        "image": image_id,
        "status": "installed",
        "kernelspec": str(spec),
        "env": env,
        "runtime": {
            "pid": runtime.get("pid"),
            "generation": runtime.get("generation"),
            "instance": (runtime.get("instance") or "")[:16],
            "records_linked": runtime.get("records_linked"),
            "scopes": runtime.get("scopes", []),
        },
        "backups": [],
    }
    if dry_run:
        result["status"] = "would-install"
        return result
    spec.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for name in ("kernel.json", "loam_image_kernel.py", "loam_image_launch.py"):
        target = spec / name
        if target.exists():
            backup = target.with_name(target.name + ".pre-loam-image-" + stamp)
            shutil.copy2(target, backup)
            result["backups"].append(str(backup))
    shutil.copy2(HERE / "loam_image_kernel.py", spec / "loam_image_kernel.py")
    shutil.copy2(HERE / "loam_image_launch.py", spec / "loam_image_launch.py")
    atomic_write(spec / "kernel.json", (json.dumps(kernel, indent=1) + "\n").encode(), 0o644)
    result["kernel_json_sha256"] = sha256(spec / "kernel.json")
    result["kernel_py_sha256"] = sha256(spec / "loam_image_kernel.py")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--kernelspec-root", required=True)
    parser.add_argument("--desktop", default=None)
    parser.add_argument("--image", default=None)
    parser.add_argument("--actor", required=True)
    parser.add_argument("--socket", required=True)
    parser.add_argument("--loamd", default="loamd")
    parser.add_argument("--allow-prod", action="store_true")
    parser.add_argument("--allow-mutation", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    policy = json.loads(Path(args.policy).read_text())
    desktop = args.desktop or policy.get("default_desktop")
    desk, selected = image_entries(policy, desktop, args.image)
    results = [
        install_one(image_id, entry, desktop, desk, args.actor, args.socket,
                    args.loamd, args.kernelspec_root, args.allow_prod,
                    args.allow_mutation, args.dry_run)
        for image_id, entry in selected
    ]
    print(json.dumps({
        "desktop": desktop,
        "policy": str(Path(args.policy)),
        "kernelspec_root": str(Path(args.kernelspec_root)),
        "results": results,
    }, indent=2, sort_keys=True))
    if any(item["status"] == "refused" for item in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
