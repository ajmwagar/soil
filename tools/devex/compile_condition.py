#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Turn an actual compiler stderr failure into a native Soil condition result.

The compiler is unchanged. This host adapter invokes the existing bootstrapped
compiler CLI, preserves its exact stderr message, and emits the native condition
shape with abort/retry descriptors. It does not parse or invent source spans.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

MAX_STDERR = 16 * 1024


def q(text: str) -> str:
    return json.dumps(text)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--source", required=True)
    p.add_argument("--source-id", required=True)
    p.add_argument("--soil-run", default="./scripts/soil-run.sh")
    p.add_argument("--output", default=None)
    args = p.parse_args()
    source = Path(args.source).read_text(encoding="utf-8")
    run = subprocess.run(
        [args.soil_run, "core/prelude.soil", source,
         "compiler/core.soil", "compiler/main.soil"],
        capture_output=True, text=True, timeout=60,
    )
    stderr = run.stderr.strip()
    stdout = run.stdout.strip()
    if run.returncode == 0 and not stderr:
        raise SystemExit("compiler did not report a failure")
    if not stderr:
        raise SystemExit("compiler failure had no stderr diagnostic")
    if len(stderr) > MAX_STDERR:
        stderr = stderr[:MAX_STDERR] + "…"
    message = stderr.splitlines()[0]
    restarts = (
        "((:name abort) (:description \"Abandon this compile and keep the image\")) "
        "((:name retry) (:description \"Correct the source and compile again\"))"
    )
    condition = (
        "((:type condition) (:kind compile-error) "
        f"(:message {q(message)}) "
        f"(:data ((:phase \"compile\") (:source {q(args.source_id)}) "
        f"(:compiler_stdout_bytes {len(stdout.encode())}))) "
        f"(:restarts ({restarts})))"
    )
    result = (
        "((:type repl-result) "
        f"(:value {condition}) "
        f"(:text {q(message)}) "
        "(:presentation nil))\n"
    )
    if args.output:
        Path(args.output).write_text(result, encoding="utf-8")
    else:
        sys.stdout.write(result)
    print(json.dumps({
        "source": args.source_id, "kind": "compile-error", "message": message,
        "compiler_exit": run.returncode, "stdout_bytes": len(stdout.encode()),
        "restarts": ["abort", "retry"],
    }, sort_keys=True), file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, subprocess.SubprocessError) as error:
        print(f"compile_condition: refused: {error}", file=sys.stderr)
        raise SystemExit(1)
