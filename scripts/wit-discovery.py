#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Emit a machine-readable WIT discovery manifest for REPL/LSP/codemode.

Input is WIT plus wasm-tools' JSON encoding. This is not a second catalog:
package names, versions, docs, signatures, resources and handles are read from
the WIT graph. Source locations and digests are read from the files on disk.
The optional root label names the provider (for example `soil` or `loam`).

Usage:
  scripts/wit-discovery.py --root soil=wit > wit/discovery.json
  scripts/wit-discovery.py --root soil=wit --root loam=../loam/wit
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SCHEMA = "soil.wit.discovery@1"
PACKAGE_RE = re.compile(r"^[ \t]*package[ \t]+([^\s;{]+)", re.MULTILINE)


def sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def wit_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    return sorted(path for path in root.rglob("*.wit") if path.is_file())


def package_sources(root: Path) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in wit_files(root):
        text = path.read_text(encoding="utf-8")
        for package in PACKAGE_RE.findall(text):
            found.setdefault(package, []).append(os.path.relpath(path, Path.cwd()))
    for files in found.values():
        files.sort()
    return found


def type_expr(types: list, value) -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, int) or value < 0 or value >= len(types):
        return f"type#{value}"
    ty = types[value]
    name = ty.get("name")
    kind = ty.get("kind")
    if name:
        return name
    if isinstance(kind, str):
        return kind
    if not isinstance(kind, dict) or not kind:
        return f"type#{value}"
    key, body = next(iter(kind.items()))
    if key == "handle" and isinstance(body, dict):
        arm, target = next(iter(body.items()))
        target_name = types[target].get("name") or f"type#{target}"
        return f"{arm}<{target_name}>"
    if key in {"list", "option", "future", "stream"}:
        return f"{key}<{type_expr(types, body)}>"
    if key == "result":
        ok = body.get("ok")
        err = body.get("err")
        ok_text = "unit" if ok is None else type_expr(types, ok)
        err_text = "none" if err is None else type_expr(types, err)
        return f"result<{ok_text}, {err_text}>"
    if key == "tuple":
        inner = ", ".join(type_expr(types, item) for item in body.get("types", []))
        return f"tuple<{inner}>"
    return name or key


def function_record(types: list, func: dict) -> dict:
    params = [
        {"name": param["name"], "type": type_expr(types, param["type"])}
        for param in func.get("params", [])
    ]
    result = "unit" if func.get("result") is None else type_expr(types, func["result"])
    signature = ", ".join(f'{item["name"]}: {item["type"]}' for item in params)
    record = {
        "name": func["name"],
        "kind": func.get("kind"),
        "params": params,
        "result": result,
        "signature": f'{func["name"]}({signature}) -> {result}',
    }
    docs = func.get("docs", {}).get("contents")
    if docs:
        record["docs"] = docs
    return record


def resource_records(types: list, interface: dict) -> list[dict]:
    resources = []
    interface_types = interface.get("types", {})
    functions = interface.get("functions", {})
    for name, type_id in sorted(interface_types.items()):
        ty = types[type_id]
        if ty.get("kind") != "resource":
            continue
        methods = []
        for func in functions.values():
            kind = func.get("kind")
            if isinstance(kind, dict) and kind.get("method") == type_id:
                methods.append(function_record(types, func))
        record = {
            "name": name,
            "type_id": type_id,
            # WIT owns the drop semantics for an owned handle. There is no
            # separate destructor to invent in the manifest.
            "drop": "implicit-on-owned-handle",
            "methods": sorted(methods, key=lambda item: item["name"]),
        }
        docs = ty.get("docs", {}).get("contents")
        if docs:
            record["docs"] = docs
        resources.append(record)
    return resources


def handle_records(types: list) -> list[dict]:
    handles = []
    for type_id, ty in enumerate(types):
        kind = ty.get("kind")
        if not isinstance(kind, dict) or "handle" not in kind:
            continue
        body = kind["handle"]
        if not isinstance(body, dict) or not body:
            continue
        arm, target = next(iter(body.items()))
        handles.append(
            {
                "type_id": type_id,
                "kind": arm,
                "resource": types[target].get("name") or f"type#{target}",
                "resource_type_id": target,
            }
        )
    return handles


def package_record(
    root_label: str,
    root: Path,
    package: dict,
    raw: dict,
    sources: dict[str, list[str]],
) -> dict:
    types = raw["types"]
    name = package["name"]
    base = name.split("@", 1)[0]
    version = name.split("@", 1)[1] if "@" in name else None
    files = sources.get(name, [])
    if not files:
        files = [os.path.relpath(root, Path.cwd())]
    content = b"".join(Path(path).read_bytes() for path in files)
    interfaces = []
    for interface_name, interface_id in sorted(package.get("interfaces", {}).items()):
        interface = raw["interfaces"][interface_id]
        functions = [
            function_record(types, func)
            for func in sorted(interface.get("functions", {}).values(), key=lambda item: item["name"])
        ]
        record = {
            "name": interface_name,
            "grant": base,
            "functions": functions,
            "resources": resource_records(types, interface),
            "types": interface.get("types", {}),
        }
        docs = interface.get("docs", {}).get("contents")
        if docs:
            record["docs"] = docs
        interfaces.append(record)
    record = {
        "name": name,
        "interface": base,
        "version": version,
        "provider": root_label,
        "providers": [root_label],
        "grants": [base],
        "source": {
            "root": os.path.relpath(root, Path.cwd()) if root.is_dir() else os.path.relpath(root, Path.cwd()),
            "files": files,
            "digest": sha256_bytes(content),
            "file_digests": {path: sha256_bytes(Path(path).read_bytes()) for path in files},
        },
        "interfaces": interfaces,
        "handles": handle_records(types),
    }
    docs = package.get("docs", {}).get("contents")
    if docs:
        record["docs"] = docs
    return record


def wit_documents(root: Path) -> list[dict]:
    """Parse one WIT graph, or a collection of sibling packages.

    A directory can be one package with deps/, or several independent packages
    (canonical Soil's wit/ is the latter). Do not invent one package name for
    the collection: parse each top-level file when the directory is not a graph.
    """
    command = ["wasm-tools", "component", "wit", "-j", str(root)]
    result = subprocess.run(command, text=True, capture_output=True)
    if result.returncode == 0:
        return [json.loads(result.stdout)]
    if not root.is_dir():
        sys.stderr.write(result.stderr)
        raise subprocess.CalledProcessError(result.returncode, command)
    files = sorted(root.glob("*.wit"))
    if not files:
        sys.stderr.write(result.stderr)
        raise subprocess.CalledProcessError(result.returncode, command)
    documents = []
    for path in files:
        documents.append(
            json.loads(
                subprocess.check_output(
                    ["wasm-tools", "component", "wit", "-j", str(path)], text=True
                )
            )
        )
    return documents


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--root",
        action="append",
        required=True,
        metavar="[LABEL=]PATH",
        help="WIT file or directory; LABEL names the provider",
    )
    args = parser.parse_args()

    packages: dict[str, dict] = {}
    for item in args.root:
        if "=" in item:
            label, path_text = item.split("=", 1)
        else:
            label, path_text = Path(item).name, item
        root = Path(path_text).resolve()
        if not root.exists():
            print(f"wit-discovery: missing root {root}", file=sys.stderr)
            return 2
        sources = package_sources(root)
        for raw in wit_documents(root):
            for package in raw.get("packages", []):
                name = package["name"]
                record = package_record(label, root, package, raw, sources)
                if name in packages:
                    existing = packages[name]
                    if existing["source"]["digest"] != record["source"]["digest"]:
                        print(
                            f"wit-discovery: conflicting sources for {name}; "
                            "refusing to merge different contracts",
                            file=sys.stderr,
                        )
                        return 3
                    existing["providers"] = sorted(
                        set(existing.get("providers", [])) | set(record.get("providers", []))
                    )
                    existing["source"]["files"] = sorted(
                        set(existing["source"]["files"]) | set(record["source"]["files"])
                    )
                    existing["source"]["file_digests"].update(record["source"]["file_digests"])
                else:
                    packages[name] = record

    manifest = {
        "schema": SCHEMA,
        "packages": [packages[name] for name in sorted(packages)],
    }
    json.dump(manifest, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
