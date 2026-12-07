#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Bounded timed PNG frame sequence for the Kitty REPL demo.

This is a fixture player, not a live media-stream decoder. The manifest carries
the same public stream geometry/rate fields used by media.video_stream.v1, but
frames are explicit PNGs under a host-authorized directory. No codec is loaded
and no URL is fetched.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

from media_fetch import MAX_BYTES, sniff

MAX_FRAMES = 8


def validate(manifest_path, frames_dir):
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    width = int(manifest.get("width", 0))
    height = int(manifest.get("height", 0))
    rate = int(manifest.get("frame_rate_millihz", 0))
    frames = manifest.get("frames")
    if not (1 <= width <= 8192 and 1 <= height <= 8192):
        raise ValueError("stream dimensions are out of bounds")
    if not (1 <= rate <= 30000):
        raise ValueError("frame rate is out of bounds")
    if not isinstance(frames, list) or not 1 <= len(frames) <= MAX_FRAMES:
        raise ValueError("frame count is out of bounds")
    root = Path(frames_dir).resolve()
    checked = []
    for name in frames:
        if not isinstance(name, str) or Path(name).name != name:
            raise ValueError("frame names must be plain basenames")
        path = (root / name).resolve()
        if root not in path.parents:
            raise ValueError("frame escapes the authorized directory")
        data = path.read_bytes()
        if not 1 <= len(data) <= MAX_BYTES:
            raise ValueError("frame is not bounded")
        mime, fw, fh = sniff(data)
        if (fw, fh) != (width, height):
            raise ValueError(f"frame geometry {fw}x{fh} does not match {width}x{height}")
        checked.append((path, hashlib.sha256(data).hexdigest(), mime))
    return manifest, width, height, rate, checked


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--manifest", required=True)
    p.add_argument("--frames-dir", required=True)
    p.add_argument("--kitten", default="/Applications/kitty.app/Contents/MacOS/kitten")
    p.add_argument("--place", default="40x20@2x2")
    p.add_argument("--validate-only", action="store_true")
    args = p.parse_args()
    manifest, width, height, rate, frames = validate(args.manifest, args.frames_dir)
    print(json.dumps({
        "stream_id": manifest.get("stream_id"), "width": width, "height": height,
        "frame_rate_millihz": rate, "frames": len(frames),
        "sha256": [item[1] for item in frames],
    }, sort_keys=True), file=sys.stderr)
    if args.validate_only:
        return 0
    if not Path(args.kitten).exists():
        raise ValueError("kitty kitten not found")
    detected = subprocess.run(
        [args.kitten, "icat", "--detect-support", "--detection-timeout", "3"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, text=True, timeout=8,
    )
    if detected.returncode != 0:
        print("frame sequence: kitty graphics unsupported; text fixture fallback", file=sys.stderr)
        return 2

    stop = False
    def cancel(_signum, _frame):
        nonlocal stop
        stop = True

    old = signal.signal(signal.SIGINT, cancel)
    played = skipped = 0
    start = time.monotonic()
    try:
        for index, (path, _sha, _mime) in enumerate(frames):
            if stop:
                break
            deadline = start + index / (rate / 1000.0)
            now = time.monotonic()
            if now > deadline + 0.5:
                skipped += 1
                continue
            if now < deadline:
                time.sleep(deadline - now)
            subprocess.run([args.kitten, "icat", "--clear"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run([args.kitten, "icat", "--place", args.place, "--stdin", "no", str(path)],
                           check=True, stdin=subprocess.DEVNULL)
            played += 1
    except KeyboardInterrupt:
        stop = True
    finally:
        signal.signal(signal.SIGINT, old)
        subprocess.run([args.kitten, "icat", "--clear"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(json.dumps({"played": played, "skipped": skipped, "cancelled": stop,
                      "cleared": True}, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        print(f"frame_sequence: refused: {error}", file=sys.stderr)
        raise SystemExit(1)
