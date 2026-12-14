#!/bin/sh
# SPDX-License-Identifier: MIT OR Apache-2.0
# Bounded sidecar contract check. No Loam or Jupyter process is touched.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PYTHON=${PYTHON:-python3}
"$PYTHON" - "$HERE/bin/symengine-host" <<'PY'
import json, os, subprocess, sys, time
binary = sys.argv[1]
limits = {"max_expression_bytes": 4096, "max_result_bytes": 65536,
          "max_terms": 512, "timeout_ms": 5000}
requests = [
    {"method": "derivative", "payload": {"expression": "x^3 - 3*x + 1", "variable": "x", "limits": limits}},
    {"method": "simplify", "payload": {"expression": "2*x + x", "limits": limits}},
    {"method": "evaluate", "payload": {"expression": "x^3 - 3*x + 1", "assignments": [{"name": "x", "value": 2}], "limits": limits}},
    {"method": "sample", "payload": {"expression": "x^2", "variable": "x", "start": -1, "end": 1, "count": 3, "limits": limits}},
    {"method": "derivative", "payload": {"expression": "not math (", "variable": "x", "limits": limits}},
    {"method": "stall", "payload": {"ms": 10000,
     "limits": dict(limits, timeout_ms=150)}},
    {"method": "derivative", "payload": {"expression": "x^2", "variable": "x", "limits": limits}},
]
wire = "\n".join(json.dumps(item) for item in requests) + "\n"
started = time.monotonic()
run = subprocess.run([binary], input=wire, text=True, capture_output=True, check=True,
                     env=dict(os.environ, SYMENGINE_TEST_ALLOW_STALL="1"))
elapsed = time.monotonic() - started
lines = [json.loads(line) for line in run.stdout.splitlines()]
assert lines[0]["payload"]["expression"] == "-3 + 3*x**2", lines[0]
assert isinstance(lines[0]["payload"]["latex"], str) and lines[0]["payload"]["latex"], lines[0]
assert lines[1]["payload"]["expression"] == "3*x", lines[1]
assert lines[2]["payload"]["precision"] == "approximate" and lines[2]["payload"]["numeric"] == 3.0, lines[2]
assert lines[3]["payload"] == [{"x": -1.0, "y": 1.0}, {"x": 0.0, "y": 0.0}, {"x": 1.0, "y": 1.0}], lines[3]
assert lines[4] == {"ok": False, "error": "invalid"}, lines[4]
assert lines[5] == {"ok": True, "payload": {"typed_error": "timeout"}}, lines[5]
assert lines[6]["ok"] is True and lines[6]["payload"]["expression"] == "2*x", lines[6]
assert elapsed < 5, elapsed
print("symengine sidecar ok (hard timeout killed stalled worker; next request survived)")
PY
