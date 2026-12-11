#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Install Soil's JupyterLab highlighting metadata and canonical bridge.

This is the reproducible app-owner recipe for the first highlighting increment.
It copies the current canonical_kernel.py (which advertises
language_info.codemirror_mode in its live kernel_info reply) into an existing
kernelspec. It preserves kernel.json exactly: JupyterLab 4 reads language_info
from the running kernel, not from kernel.json.

The recipe does not restart JupyterLab and does not touch a running kernel.
Existing kernels keep their old language_info until they are restarted; new
kernels show Lisp-style Soil highlighting on the next notebook/browser load.

Usage:
  python3 install_highlight.py --kernelspec-dir /path/to/kernels/soil
  python3 install_highlight.py --kernelspec-dir ... --dry-run
"""
import argparse
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
LANGUAGE_INFO = {
    "name": "soil",
    "mimetype": "text/x-soil",
    "file_extension": ".soil",
    "codemirror_mode": {
        "name": "Common Lisp",
        "mime": "text/x-common-lisp",
    },
}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def install(kernelspec_dir, source, dry_run=False):
    kernelspec_dir = Path(kernelspec_dir)
    source = Path(source)
    target_kernel = kernelspec_dir / "canonical_kernel.py"
    target_json = kernelspec_dir / "kernel.json"
    for required in (target_json, source):
        if not required.exists():
            raise SystemExit("missing required file: %s" % required)
    # JupyterLab 4 gets language_info from the live kernel_info reply, not from
    # kernel.json. Parse the existing spec to fail early on malformed metadata,
    # but leave argv/env/display_name and every other field untouched.
    json.loads(target_json.read_text())
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    result = {
        "kernelspec_dir": str(kernelspec_dir),
        "source": str(source),
        "dry_run": dry_run,
        "before": {
            "kernel_json_sha256": sha256(target_json),
            "canonical_kernel_sha256": sha256(target_kernel) if target_kernel.exists() else None,
        },
        "language_info": LANGUAGE_INFO,
        "backups": [],
    }
    if dry_run:
        result["action"] = "would install"
        return result
    if target_kernel.exists():
        backup = target_kernel.with_name(target_kernel.name + ".pre-highlight-" + stamp)
        shutil.copy2(target_kernel, backup)
        result["backups"].append(str(backup))
    shutil.copy2(source, target_kernel)
    os.chmod(target_kernel, 0o644)
    result["after"] = {
        "kernel_json_sha256": sha256(target_json),
        "canonical_kernel_sha256": sha256(target_kernel),
    }
    result["action"] = "installed"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernelspec-dir", required=True)
    parser.add_argument("--source", default=str(HERE / "canonical_kernel.py"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    print(json.dumps(install(args.kernelspec_dir, args.source, args.dry_run), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
