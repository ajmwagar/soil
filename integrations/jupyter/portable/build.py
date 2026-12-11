#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Build the versioned, self-contained portable Soil kernel artifact."""
import argparse
import ast
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]


def tag():
    system = "linux" if sys.platform.startswith("linux") else ("darwin" if sys.platform == "darwin" else sys.platform)
    machine = platform.machine().lower()
    machine = {"amd64": "x86_64", "x86-64": "x86_64", "aarch64": "arm64", "arm64": "arm64"}.get(machine, machine)
    return "%s-%s" % (system, machine)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_modules():
    source = (REPO_ROOT / "integrations/jupyter/canonical_kernel.py").read_text()
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(target, "id", None) == "MODULES" for target in node.targets):
            return list(ast.literal_eval(node.value))
    raise SystemExit("build.py: canonical_kernel.py has no MODULES")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="0.4.0")
    parser.add_argument("--canonical-root", default=os.environ.get("SOIL_CANONICAL_ROOT", os.path.expanduser("~/work/jupyter-soil-501257e2")))
    parser.add_argument("--wasm", default=os.environ.get("SOIL_WASM", os.path.expanduser("~/src/soil-rust-pilot/target/wasm32-wasip2/release/soil-wasm.wasm")))
    parser.add_argument("--wasmtime", default=os.environ.get("SOIL_WASMTIME", os.path.expanduser("~/.local/opt/wasmtime-v48/wasmtime")))
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    canonical = Path(args.canonical_root).resolve()
    wasm = Path(args.wasm).resolve()
    wasmtime = Path(args.wasmtime).resolve()
    for path in (canonical / "core/prelude.soil", wasm, wasmtime):
        if not path.exists():
            raise SystemExit("build.py: missing %s" % path)
    platform_tag = tag()
    name = "soil-jupyter-portable-%s-%s" % (args.version, platform_tag)
    out = Path(args.out or ("/tmp/%s.tar.gz" % name)).resolve()
    staging_parent = Path(tempfile.mkdtemp(prefix="soil-portable-build-"))
    staging = staging_parent / name
    try:
        (staging / "share/soil-canonical").mkdir(parents=True)
        (staging / "share/vfs").mkdir(parents=True)
        (staging / "bin").mkdir()
        (staging / "examples").mkdir()
        (staging / "adapters").mkdir()
        for module in canonical_modules():
            source = canonical / module
            if not source.exists():
                raise SystemExit("build.py: missing canonical module %s" % source)
            destination = staging / "share/soil-canonical" / module
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
        shutil.copy2(canonical / "core/prelude.soil", staging / "share/soil-canonical/core/prelude.soil")
        shutil.copy2(wasm, staging / "share/soil-wasm.wasm")
        shutil.copy2(wasmtime, staging / ("bin/wasmtime-" + platform_tag))
        os.chmod(staging / ("bin/wasmtime-" + platform_tag), 0o755)
        (staging / "share/vfs/.keep").write_text("portable VFS root; inline multimedia does not require it\n")
        for name_ in ("launch.py", "install.py", "smoke.py", "requirements.lock"):
            shutil.copy2(HERE / name_, staging / name_)
        shutil.copy2(REPO_ROOT / "integrations/jupyter/canonical_kernel.py", staging / "canonical_kernel.py")
        shutil.copy2(HERE / "examples/soil-media-immediate.ipynb", staging / "examples/soil-media-immediate.ipynb")
        for adapter in (HERE / "adapters").glob("*"):
            if adapter.is_file():
                shutil.copy2(adapter, staging / "adapters" / adapter.name)
        kernel = {
            "argv": ["python", "{resource_dir}/launch.py", "-f", "{connection_file}"],
            "display_name": "Soil (portable %s)" % args.version,
            "language": "soil",
            "metadata": {"soil_portable": {"version": args.version, "platform": platform_tag}},
        }
        (staging / "kernel.json").write_text(json.dumps(kernel, indent=1) + "\n")
        commit = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        canonical_commit = subprocess.run(["git", "-C", str(canonical), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        wasmtime_version = subprocess.run([str(wasmtime), "--version"], capture_output=True, text=True, check=True).stdout.strip()
        files = {}
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                files[str(path.relative_to(staging))] = {"sha256": sha256(path), "bytes": path.stat().st_size}
        manifest = {
            "schema": "soil.jupyter.portable.v1",
            "name": "soil",
            "version": args.version,
            "platform": platform_tag,
            "jupyter_commit": commit,
            "canonical_commit": canonical_commit,
            "wasm_sha256": sha256(wasm),
            "wasmtime_version": wasmtime_version,
            "wasmtime_sha256": sha256(wasmtime),
            "ipykernel": "7.4.0",
            "jupyter_client": "8.10.0",
            "files": files,
        }
        (staging / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        with tarfile.open(out, "w:gz") as archive:
            archive.add(staging, arcname=name)
        digest = sha256(out)
        Path(str(out) + ".sha256").write_text(digest + "  " + out.name + "\n")
        print(json.dumps({
            "artifact": str(out),
            "sha256": digest,
            "version": args.version,
            "platform": platform_tag,
            "jupyter_commit": commit,
            "canonical_commit": canonical_commit,
            "wasm_sha256": manifest["wasm_sha256"],
            "wasmtime_sha256": manifest["wasmtime_sha256"],
            "files": len(files),
        }, indent=2, sort_keys=True))
    finally:
        shutil.rmtree(staging_parent, ignore_errors=True)


if __name__ == "__main__":
    main()
