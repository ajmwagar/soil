#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Normalize bounded MCP image/resource content into a Soil REPL result.

This adapter does not fetch URLs. It accepts the JSON result of an already
authorized MCP tool call and only decodes inline image/resource blob content.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path

from media_fetch import MAX_BYTES, descriptor_line, sniff


def inline_content(result):
    blocks = result.get("content")
    if not isinstance(blocks, list):
        raise ValueError("MCP result has no content list")
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "image":
            data = block.get("data")
            mime = block.get("mimeType") or block.get("mime_type")
            if isinstance(data, str) and isinstance(mime, str):
                return base64.b64decode(data, validate=True), mime
        if block.get("type") == "resource":
            resource = block.get("resource") or {}
            if not isinstance(resource, dict):
                continue
            blob = resource.get("blob")
            mime = resource.get("mimeType") or resource.get("mime_type")
            if isinstance(blob, str) and isinstance(mime, str):
                return base64.b64decode(blob, validate=True), mime
            if resource.get("uri"):
                raise ValueError("MCP resource URI is not fetched; an inline blob is required")
    raise ValueError("MCP result has no inline image/resource blob")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--result", required=True, help="authorized MCP tool result JSON")
    p.add_argument("--server", required=True)
    p.add_argument("--asset-out", required=True)
    p.add_argument("--descriptor", required=True)
    p.add_argument("--alt", default="")
    p.add_argument("--generation", type=int, default=1)
    args = p.parse_args()

    result = json.loads(Path(args.result).read_text(encoding="utf-8"))
    data, declared = inline_content(result)
    if not 1 <= len(data) <= MAX_BYTES:
        raise ValueError("MCP content is not bounded")
    mime, width, height = sniff(data)
    if declared != mime:
        raise ValueError(f"MCP media type mismatch: declared {declared}, sniffed {mime}")
    sha = hashlib.sha256(data).hexdigest()
    out = Path(args.asset_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    alt = args.alt or f"{mime} from MCP {args.server}"
    descriptor = descriptor_line(
        sha, "sha256:" + sha, mime, len(data), width, height,
        alt, f"mcp:{args.server}", args.generation,
        f"mcp:{args.server}:content",
    )
    Path(args.descriptor).write_text(descriptor, encoding="utf-8")
    print(json.dumps({
        "source_server": args.server, "sha256": sha, "media_type": mime,
        "byte_length": len(data), "width": width, "height": height,
        "descriptor": args.descriptor, "asset": str(out),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, json.JSONDecodeError, base64.binascii.Error) as error:
        print(f"mcp_media: refused: {error}", file=sys.stderr)
        raise SystemExit(1)
