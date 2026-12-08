#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Install least-privilege per-owner Soil kernelspecs.

Each owner gets a private root with its own VFS root, HOME/XDG/TMPDIR, and
kernelspec directory. Kernelspec env contains only a path to a mode-0600 owner
config; ``owner_launch.py`` replaces the inherited environment with that
explicit env before starting the existing canonical or Loam launcher.

This tool does not start/stop/patch images, copy image records, read ambient
credentials, or write to the shared fpl VFS root.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_BASE = Path.home() / ".local/share/soil-jupyter/owners"
OWNER_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
IMAGE_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
SHARED_MARKERS = ("fungos/desktops/fpl", "desktops/fpl")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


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


def private_dir(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise SystemExit("refusing symlink owner directory: %s" % path)
    os.chmod(path, 0o700)
    return path


def assert_not_shared(path):
    text = str(Path(path).resolve())
    if any(marker in text for marker in SHARED_MARKERS):
        raise SystemExit("refusing shared owner VFS root: %s" % text)
    if text in ("/", str(Path.home())):
        raise SystemExit("refusing unsafe owner root: %s" % text)


def image_status(loamd, socket, image_id):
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


def owner_env(root, vfs_root, args):
    root = Path(root)
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(root / "home"),
        "XDG_CONFIG_HOME": str(root / "xdg-config"),
        "XDG_DATA_HOME": str(root / "xdg-data"),
        "XDG_CACHE_HOME": str(root / "xdg-cache"),
        "TMPDIR": str(root / "tmp"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "SOIL_CANONICAL_ROOT": str(Path(args.canonical_root).resolve()),
        "SOIL_WASM": str(Path(args.wasm).resolve()),
        "SOIL_WASMTIME": str(Path(args.wasmtime).resolve()),
        "SOIL_JUPYTER_VFS_ROOT": str(Path(vfs_root).resolve()),
        "SOIL_JUPYTER_VFS_BIN": str(Path(args.vfs_bin).resolve()),
        "FUNGOS_VFS_CAS": str(root / "cas"),
        "SOIL_JUPYTER_TIMEOUT": str(getattr(args, "timeout", 60)),
    }
    return env


def write_kernel_spec(spec_root, name, display_name, config_path, target,
                      metadata, python):
    spec = private_dir(Path(spec_root) / name)
    for source in ("canonical_kernel.py", "canonical_launch.py",
                   "loam_image_kernel.py", "loam_image_launch.py", "owner_launch.py"):
        src = HERE / source
        if src.exists():
            shutil.copy2(src, spec / source)
    kernel = {
        "argv": [python, "{resource_dir}/owner_launch.py", "-f", "{connection_file}"],
        "display_name": display_name,
        "language": "soil",
        "env": {"SOIL_OWNER_CONFIG": str(Path(config_path).resolve())},
        "metadata": metadata,
    }
    atomic_write(spec / "kernel.json", (json.dumps(kernel, indent=1) + "\n").encode(), 0o600)
    return spec, kernel


def install(args):
    python_path = str(Path(args.python).expanduser().absolute())
    owner = args.owner.lower()
    if not OWNER_RE.match(owner):
        raise SystemExit("invalid owner id: %s" % args.owner)
    base = Path(args.base).expanduser().resolve()
    assert_not_shared(base)
    private_dir(base)
    root = private_dir(base / owner)
    vfs_root = private_dir(root / "vfs")
    for name in ("home", "tmp", "xdg-config", "xdg-data", "xdg-cache", "config", "kernels", "cas"):
        private_dir(root / name)
    assert_not_shared(vfs_root)
    canonical_env = owner_env(root, vfs_root, args)
    canonical_config = root / "config" / "canonical.json"
    atomic_write(canonical_config, (json.dumps({
        "schema": "soil.owner.kernel.v1",
        "owner": owner,
        "target": "canonical_launch.py",
        "python": python_path,
        "env": canonical_env,
    }, indent=1, sort_keys=True) + "\n").encode(), 0o600)
    canonical_spec, canonical_kernel = write_kernel_spec(
        root / "kernels", "soil-" + owner, "Soil · %s" % owner.upper(),
        canonical_config, "canonical_launch.py",
        {"owner": owner, "capabilities": ["canonical-execution", "audio", "presentation"]},
        python_path,
    )
    result = {
        "owner": owner,
        "status": "installed",
        "root": str(root),
        "vfs_root": str(vfs_root),
        "canonical_kernelspec": str(canonical_spec),
        "canonical_kernel_json_sha256": sha256(canonical_spec / "kernel.json"),
        "canonical_config_sha256": sha256(canonical_config),
        "image": None,
        "security": {
            "shared_vfs_root": False,
            "ambient_credentials": False,
            "kernel_env": "explicit-owner-config-only",
            "image_mutation": False,
            "image_state_copied": False,
        },
    }
    image_args = (getattr(args, "image_id", None), getattr(args, "image_actor", None), getattr(args, "image_socket", None))
    if any(image_args):
        if not all(image_args):
            raise SystemExit("--image-id, --image-actor, and --image-socket are required together")
        image_id = args.image_id
        if not IMAGE_RE.match(image_id):
            raise SystemExit("invalid image id: %s" % image_id)
        if getattr(args, "image_environment", "dev") == "prod" and not getattr(args, "allow_prod", False):
            raise SystemExit("refusing production image attach by default")
        data, error = image_status(args.loamd, args.image_socket, image_id)
        if error:
            raise SystemExit("image status failed: %s" % error)
        view = data.get("view") or {}
        runtime = data.get("runtime") or {}
        principal = view.get("principal_actor") or ""
        if principal != args.image_actor:
            raise SystemExit(
                "image principal %r does not match owner actor %r" % (principal, args.image_actor))
        scopes = set(runtime.get("scopes") or [])
        if not {"inspect", "call"}.issubset(scopes):
            raise SystemExit("image scopes do not include inspect+call")
        image_env = dict(canonical_env)
        image_env.update({
            "LOAM_IMAGE_ID": image_id,
            "LOAM_IMAGE_ACTOR": args.image_actor,
            "LOAM_IMAGE_CONTEXT": getattr(args, "image_context", None) or view.get("context", ""),
            "LOAM_IMAGE_SOCKET": str(Path(args.image_socket).resolve()),
            "LOAMD_BIN": str(Path(args.loamd).resolve()),
            "LOAM_IMAGE_DESKTOP": owner,
            "LOAM_IMAGE_ALLOW_MUTATION": "0",
        })
        image_config = root / "config" / ("image-" + image_id + ".json")
        atomic_write(image_config, (json.dumps({
            "schema": "soil.owner.image-kernel.v1",
            "owner": owner,
            "target": "loam_image_launch.py",
            "python": python_path,
            "env": image_env,
        }, indent=1, sort_keys=True) + "\n").encode(), 0o600)
        image_spec, _ = write_kernel_spec(
            root / "kernels", "loam-%s-%s" % (owner, image_id.lower()),
            "Soil live image · %s / %s" % (owner.upper(), image_id),
            image_config, "loam_image_launch.py",
            {"owner": owner, "loam_image": {
                "id": image_id, "actor": args.image_actor,
                "context": getattr(args, "image_context", None) or view.get("context", ""),
                "environment": getattr(args, "image_environment", "dev"), "mutation": False,
            }},
            python_path,
        )
        result["image"] = {
            "id": image_id,
            "actor": args.image_actor,
            "context": getattr(args, "image_context", None) or view.get("context", ""),
            "kernelspec": str(image_spec),
            "kernel_json_sha256": sha256(image_spec / "kernel.json"),
            "config_sha256": sha256(image_config),
            "principal": principal,
            "scopes": sorted(scopes),
            "generation": runtime.get("generation"),
        }
    manifest = root / "owner.json"
    atomic_write(manifest, (json.dumps(result, indent=1, sort_keys=True) + "\n").encode(), 0o600)
    result["manifest"] = str(manifest)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--base", default=str(DEFAULT_BASE))
    parser.add_argument("--canonical-root", required=True)
    parser.add_argument("--wasm", required=True)
    parser.add_argument("--wasmtime", required=True)
    parser.add_argument("--vfs-bin", required=True)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--image-id", default=None)
    parser.add_argument("--image-actor", default=None)
    parser.add_argument("--image-context", default=None)
    parser.add_argument("--image-socket", default=None)
    parser.add_argument("--image-environment", default="dev")
    parser.add_argument("--loamd", default="loamd")
    parser.add_argument("--allow-prod", action="store_true")
    args = parser.parse_args()
    print(json.dumps(install(args), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
