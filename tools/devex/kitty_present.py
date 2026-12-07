#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Validate a Soil presentation result and place its bounded asset in Kitty.

The descriptor is Soil data, never terminal escapes. This adapter accepts only a
host-supplied asset path, verifies the descriptor's SHA-256/length before use,
and delegates capability negotiation, placement and cleanup to `kitten icat`.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HEX = re.compile(r"^[0-9a-f]{64}$")
MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


def tokenize(text: str):
    i = 0
    while i < len(text):
        c = text[i]
        if c.isspace():
            i += 1
        elif c in "()":
            yield c
            i += 1
        elif c == '"':
            i += 1
            out = []
            while i < len(text) and text[i] != '"':
                if text[i] == "\\" and i + 1 < len(text):
                    esc = text[i + 1]
                    out.append({"n": "\n", "t": "\t", "r": "\r"}.get(esc, esc))
                    i += 2
                else:
                    out.append(text[i])
                    i += 1
            if i >= len(text):
                raise ValueError("unterminated string")
            i += 1
            yield ("string", "".join(out))
        else:
            j = i
            while j < len(text) and not text[j].isspace() and text[j] not in "()":
                j += 1
            yield ("atom", text[i:j])
            i = j


def parse(text: str):
    tokens = list(tokenize(text))
    pos = 0

    def form():
        nonlocal pos
        if pos >= len(tokens):
            raise ValueError("unexpected eof")
        tok = tokens[pos]
        pos += 1
        if tok == "(":
            out = []
            while pos < len(tokens) and tokens[pos] != ")":
                out.append(form())
            if pos >= len(tokens) or tokens[pos] != ")":
                raise ValueError("unterminated list")
            pos += 1
            return out
        if tok == ")":
            raise ValueError("unexpected )")
        if isinstance(tok, tuple):
            kind, value = tok
            if kind == "string":
                return value
            if value.startswith(":") or value in {"presentation", "image", "repl-result"}:
                return value
            try:
                return int(value)
            except ValueError:
                return value
        return tok

    first = form()
    if pos != len(tokens):
        raise ValueError("trailing tokens")
    return first


def assoc(form, key):
    if not isinstance(form, list):
        return None
    for pair in form:
        if isinstance(pair, list) and len(pair) == 2 and pair[0] == key:
            return pair[1]
    return None


def descriptor_from_line(line: str):
    form = parse(line)
    if assoc(form, ":type") == "repl-result":
        presentation = assoc(form, ":presentation")
        if presentation:
            return presentation
    if assoc(form, ":type") == "presentation":
        return form
    raise ValueError("not a presentation result")


def load_descriptor(path: str):
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("((:type repl-result)") or line.startswith("((:type presentation)"):
            try:
                return descriptor_from_line(line)
            except ValueError:
                continue
    raise ValueError("no presentation result found")


def validate(desc):
    if assoc(desc, ":type") != "presentation" or assoc(desc, ":kind") != "image":
        raise ValueError("unsupported presentation")
    asset = assoc(desc, ":asset")
    sha = assoc(asset, ":sha256")
    content_id = assoc(asset, ":content_id")
    mime = assoc(asset, ":media_type")
    size = assoc(asset, ":byte_length")
    width = assoc(desc, ":width")
    height = assoc(desc, ":height")
    alt = assoc(desc, ":alt")
    inspect = assoc(desc, ":inspect")
    if not isinstance(sha, str) or not HEX.fullmatch(sha):
        raise ValueError("invalid SHA-256")
    if content_id is not None:
        if not isinstance(content_id, str) or not re.fullmatch(r"(blake3|sha256):[0-9a-f]{64}", content_id):
            raise ValueError("invalid content id")
    if mime not in MIMES:
        raise ValueError(f"unsupported MIME {mime!r}")
    if not isinstance(size, int) or not 1 <= size <= 8 * 1024 * 1024:
        raise ValueError("asset is not bounded")
    if not isinstance(width, int) or not isinstance(height, int) or not (1 <= width <= 8192 and 1 <= height <= 8192):
        raise ValueError("dimensions out of bounds")
    if not isinstance(alt, str) or len(alt) > 200 or any(ord(c) < 32 for c in alt):
        raise ValueError("invalid alt text")
    for key, limit in ((":session", 128), (":ref", 256)):
        value = assoc(inspect, key)
        if not isinstance(value, str) or not value or len(value) > limit or any(ord(c) < 32 for c in value):
            raise ValueError(f"invalid inspection {key}")
    if not isinstance(assoc(inspect, ":generation"), int) or assoc(inspect, ":generation") < 1:
        raise ValueError("invalid inspection generation")
    return sha, mime, size, width, height, alt


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--descriptor", required=True)
    parser.add_argument("--asset", required=True, help="host-authorized local image path")
    parser.add_argument("--place", default="40x20@2x2")
    parser.add_argument("--hold", type=float, default=3.0)
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--current-generation", type=int, default=None)
    parser.add_argument("--kitten", default="/Applications/kitty.app/Contents/MacOS/kitten")
    args = parser.parse_args()

    desc = load_descriptor(args.descriptor)
    sha, mime, size, width, height, alt = validate(desc)
    if args.current_generation is not None:
        generation = assoc(assoc(desc, ":inspect"), ":generation")
        if not isinstance(generation, int) or generation < args.current_generation:
            raise ValueError("stale presentation generation")
    data = Path(args.asset).read_bytes()
    if len(data) != size:
        raise SystemExit(f"asset length mismatch: descriptor {size}, actual {len(data)}")
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit("asset SHA-256 mismatch")
    print(f"presentation: ok {mime} {width}x{height} {sha[:12]}… {alt}", file=sys.stderr)
    if args.validate_only:
        return 0

    kitten = args.kitten
    if not os.path.exists(kitten):
        raise SystemExit("kitty kitten not found")
    detected = subprocess.run(
        [kitten, "icat", "--detect-support", "--detection-timeout", "3"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, text=True, timeout=8,
    )
    if detected.returncode != 0:
        print(f"kitty graphics unsupported; text fallback: {alt}", file=sys.stderr)
        return 2
    print(f"kitty graphics: {detected.stderr.strip() or 'supported'}", file=sys.stderr)
    try:
        subprocess.run(
            [kitten, "icat", "--place", args.place, "--stdin", "no", args.asset],
            check=True, stdin=subprocess.DEVNULL,
        )
        time.sleep(max(0.0, args.hold))
    finally:
        subprocess.run(
            [kitten, "icat", "--clear"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    print("kitty graphics: placed and cleared", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"presentation: refused: {error}", file=sys.stderr)
        raise SystemExit(1)
