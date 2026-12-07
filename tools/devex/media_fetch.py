#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Normalize an existing VFS image into a native Soil REPL presentation.

This is a thin host adapter over the existing `fungos-vfs` CLI and content-id
contract. It never accepts a guest URL or arbitrary path: the caller supplies a
VFS root and a workspace-relative path, and VFS returns the content reference.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024


def sniff(data: bytes):
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        return "image/png", width, height
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        width, height = struct.unpack("<HH", data[6:10])
        return "image/gif", width, height
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                height, width = struct.unpack(">HH", data[i + 5:i + 9])
                return "image/jpeg", width, height
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                i += 2
            else:
                length = struct.unpack(">H", data[i + 2:i + 4])[0]
                i += 2 + length
        raise ValueError("JPEG dimensions not found")
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        raise ValueError("WebP dimensions are not supported by this host fixture")
    raise ValueError("unsupported image bytes")


def quote(text: str):
    return json.dumps(text)


def descriptor_line(sha, content_id, mime, size, width, height, alt, session, generation, ref):
    asset = (
        f'((:sha256 {quote(sha)}) (:content_id {quote(content_id)}) '
        f'(:media_type {quote(mime)}) (:byte_length {size}))'
    )
    text = f"[{mime} {width}x{height}" + (f" · {alt}" if alt else "") + "]"
    presentation = (
        f"((:type presentation) (:kind image) (:asset {asset}) "
        f"(:width {width}) (:height {height}) (:alt {quote(alt)}) "
        f"(:inspect ((:session {quote(session)}) (:generation {generation}) "
        f"(:ref {quote(ref)}))))"
    )
    return (
        f"((:type repl-result) (:value image) (:text {quote(text)}) "
        f"(:presentation {presentation}))\n"
    )


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--vfs-bin", default="fungos-vfs")
    p.add_argument("--vfs-root", required=True)
    p.add_argument("--path", required=True, help="workspace-relative VFS path")
    p.add_argument("--source-node", required=True)
    p.add_argument("--asset-out", required=True)
    p.add_argument("--descriptor", required=True)
    p.add_argument("--alt", default="")
    p.add_argument("--generation", type=int, default=1)
    p.add_argument("--inspect-ref", default=None)
    args = p.parse_args()

    stat = subprocess.run(
        [args.vfs_bin, "--root", args.vfs_root, "stat", "--json", args.path],
        check=True, capture_output=True, text=True, timeout=15,
    )
    entry = json.loads(stat.stdout)
    size = int(entry.get("size", 0))
    if not 1 <= size <= MAX_BYTES:
        raise SystemExit("VFS entry is not a bounded image")
    content_id = entry.get("content_id", "")
    if not content_id.startswith("blake3:"):
        raise SystemExit("VFS entry has no blake3 content id")

    out = Path(args.asset_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [args.vfs_bin, "--root", args.vfs_root, "get", "--output", str(out), args.path],
        check=True, capture_output=True, timeout=30,
    )
    data = out.read_bytes()
    if len(data) != size:
        raise SystemExit("VFS bytes do not match stat size")
    mime, width, height = sniff(data)
    sha = hashlib.sha256(data).hexdigest()
    ref = args.inspect_ref or f"vfs:{args.source_node}:{args.path}"
    if not args.alt:
        args.alt = Path(args.path).name
    Path(args.descriptor).write_text(
        descriptor_line(sha, content_id, mime, len(data), width, height,
                        args.alt, f"vfs:{args.source_node}", args.generation, ref),
        encoding="utf-8",
    )
    print(json.dumps({
        "source_node": args.source_node,
        "path": args.path,
        "content_id": content_id,
        "sha256": sha,
        "media_type": mime,
        "byte_length": len(data),
        "width": width,
        "height": height,
        "descriptor": args.descriptor,
        "asset": str(out),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        print(f"media_fetch: refused: {error}", file=sys.stderr)
        raise SystemExit(1)
