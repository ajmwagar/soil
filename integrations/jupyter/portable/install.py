#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Installer interface for the portable Soil kernel artifact.

The installer owner supplies an explicit kernelspec directory or Jupyter data
prefix. There is no ambient kernelspec home or checkout assumption. The entire
self-contained artifact (kernel bridge, canonical modules, wasm and wasmtime)
is copied into the kernelspec directory.

  python install.py --kernelspec-dir /srv/jupyter/kernels/soil \
    --python /srv/jupyter/venv/bin/python
  python install.py --prefix /srv/jupyter --python ... --name soil
"""
import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
KERNEL_FILES = ("launch.py", "canonical_kernel.py", "smoke.py", "requirements.lock", "MANIFEST.json")
DIRS = ("share", "bin", "examples", "adapters")


def target_dir(args):
    if args.kernelspec_dir:
        return Path(args.kernelspec_dir).expanduser().resolve()
    if args.prefix:
        return (Path(args.prefix).expanduser().resolve() / "share" / "jupyter" / "kernels" / args.name)
    raise SystemExit("install.py: provide --kernelspec-dir or --prefix")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernelspec-dir")
    parser.add_argument("--prefix")
    parser.add_argument("--name", default="soil")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--display-name", default="Soil (portable)")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    destination = target_dir(args)
    manifest = json.loads((HERE / "MANIFEST.json").read_text())
    plan = {
        "source": str(HERE),
        "destination": str(destination),
        "python": args.python,
        "kernel_name": args.name,
        "version": manifest.get("version"),
        "platform": manifest.get("platform"),
        "dry_run": args.dry_run,
    }
    if args.dry_run:
        print(json.dumps(plan, indent=2, sort_keys=True))
        return
    if destination.exists():
        if not args.force:
            raise SystemExit("install.py: destination exists; use --force to replace: %s" % destination)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = destination.with_name(destination.name + ".pre-portable-" + stamp)
        shutil.move(str(destination), str(backup))
        plan["backup"] = str(backup)
    destination.mkdir(parents=True, exist_ok=True)
    for name in KERNEL_FILES:
        shutil.copy2(HERE / name, destination / name)
    for name in DIRS:
        source = HERE / name
        if source.exists():
            shutil.copytree(source, destination / name)
    kernel = {
        "argv": [args.python, "{resource_dir}/launch.py", "-f", "{connection_file}"],
        "display_name": args.display_name,
        "language": "soil",
        "metadata": {
            "soil_portable": {
                "version": manifest.get("version"),
                "platform": manifest.get("platform"),
                "canonical_commit": manifest.get("canonical_commit"),
                "jupyter_commit": manifest.get("jupyter_commit"),
            }
        },
    }
    (destination / "kernel.json").write_text(json.dumps(kernel, indent=1) + "\n")
    plan["installed"] = True
    plan["kernel_json"] = str(destination / "kernel.json")
    plan["smoke"] = "%s %s --jupyter-path %s" % (
        args.python, destination / "smoke.py", destination.parent.parent)
    print(json.dumps(plan, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
