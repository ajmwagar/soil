#!/bin/sh
# SPDX-License-Identifier: MIT OR Apache-2.0
# Direct sidecar contract test. It does not start Loam, Jupyter or a browser.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$HERE/../.." && pwd)
python3 - "$HERE/bin/transmog-engineering-host" \
  "$ROOT/artifacts/journals-transmog-enclosure-1212/enclosure-coupon.ron" <<'PY'
import json, subprocess, sys
binary, ron_path = sys.argv[1], sys.argv[2]
ron = open(ron_path, encoding="utf-8").read()
limits = {"max-input-bytes": 1048576, "max-output-bytes": 4194304, "timeout-ms": 120000}
requests = [
    {"method": "geometry", "payload": {"design-ron": ron, "label": "enclosure-coupon", "limits": limits}},
    {"method": "stackup", "payload": {"outer-d-mm": 10.770, "inner-d-mm": 10.160, "pitch-mm": 82.55, "tolerance-class": "m", "limits": limits}},
    {"method": "forward-kinematics", "payload": {"link1-mm": 1000.0, "link2-mm": 600.0, "q1-rad": 0.7, "q2-rad": -1.1, "limits": limits}},
]
wire = "\n".join(json.dumps(item) for item in requests) + "\n"
run = subprocess.run([binary], input=wire, text=True, capture_output=True, timeout=300)
assert run.returncode == 0, run.stderr
lines = [json.loads(line) for line in run.stdout.splitlines()]
assert len(lines) == 3, lines
geometry, stackup, fk = lines
assert geometry["ok"] and stackup["ok"] and fk["ok"]
g = geometry["payload"]["geometry"]
assert abs(g["geometry"]["volume_mm3"] - 34622.364526613404) < 1e-6
assert g["geometry"]["triangles"] == 1764 and g["geometry"]["vertices"] == 880
assert g["dfm"]["summary"] == {"total": 4, "blockers": 1, "warnings": 2, "notes": 1}
assert g["dfm"]["verdict"] == "blocked"
assert len(geometry["payload"]["scene"]["markers"]) == 5
s = stackup["payload"]
assert abs(s["nominal-clearance-mm"] - 0.61) < 1e-12
assert abs(s["worst-clearance-mm"] - 0.21) < 1e-12
assert abs(s["worst-mismatch-mm"] - 0.60) < 1e-12
assert abs(s["margin-mm"] + 0.39) < 1e-12 and s["assembles"] is False
pose = fk["payload"]["pose"]
assert abs(pose["x-mm"] - 1317.4787836862195) < 1e-9
assert abs(pose["y-mm"] - 410.5666818525008) < 1e-9
assert abs(pose["qz"] + 0.19866933079506127) < 1e-12
ik = {"method": "inverse-kinematics", "payload": {
    "link1-mm": 1000.0, "link2-mm": 600.0, "target": pose,
    "initial-q1-rad": 0.0, "initial-q2-rad": 0.0,
    "max-iterations": 200, "position-tolerance-mm": 1e-6,
    "orientation-tolerance-rad": 1e-6, "limits": limits}}
run = subprocess.run([binary], input=json.dumps(ik) + "\n", text=True, capture_output=True, timeout=120)
result = json.loads(run.stdout)
assert result["ok"] and result["payload"]["converged"] is True
assert result["payload"]["position-error-mm"] < 1e-5
assert abs(result["payload"]["q1-rad"] - 0.7) < 1e-6
assert abs(result["payload"]["q2-rad"] + 1.1) < 1e-6
print("engineering sidecar ok: geometry, DFM, stack-up, FK, IK")
PY
