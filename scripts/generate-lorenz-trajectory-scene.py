#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Generate a compact typed 3D Lorenz trajectory scene with the verified Soil runtime.

The flow is integrated by ``lib/numerics.soil`` in the existing warm browser
WASM evaluator (default) or by the existing Loam image bridge (``--backend loam``).
Python only transcodes returned xyz arrays to little-endian float32 base64 and
adds presentation metadata. It never integrates the ODE itself.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "integrations" / "jupyter"))
DEFAULT_OUTPUT = ROOT / "artifacts" / "journals-chaoslab-3d-webgpu-1212" / "lorenz_trajectory_scene.json"
SCHEMA = "soil.trajectory3d.scene.v1"


def soil_expression(sigma, rho, beta, epsilon, dt, steps):
    return f'''(let ((trails (numerics/lorenz-trails (list 1 1 1) {epsilon!r} {sigma!r} {rho!r} {beta!r} {dt!r} {steps})))
  (json-encode
    (list
      (list :schema "{SCHEMA}")
      (list :provider (numerics/provider))
      (list :model "lorenz-63")
      (list :integrator "classical-rk4")
      (list :parameters (list (list :sigma {sigma!r}) (list :rho {rho!r}) (list :beta {beta!r})
                              (list :epsilon {epsilon!r}) (list :dt {dt!r}) (list :steps {steps})))
      (list :trails (field trails :trails))
      (list :probe (field trails :probe)))))'''


def _decode_browser_result(result: str):
    text = result.strip()
    # The REPL prints strings with quotes; JSON-encoded values may also be bare.
    if text.startswith('"') and text.endswith('"'):
        text = json.loads(text)
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end < start:
        raise ValueError("Soil result did not contain a JSON object")
    return json.loads(text[start:end + 1])


def _run(command, timeout):
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or f"command failed: {command}").strip()[:4000])
    return proc.stdout


def evaluate_soil(expression, backend, timeout, browser):
    if backend == "loam":
        from mu_trajectory3d_bridge import compute_with_loam

        return compute_with_loam(expression, timeout=timeout)
    with tempfile.NamedTemporaryFile("w", suffix=".soil", delete=False, dir=str(ROOT / "artifacts")) as handle:
        handle.write(expression)
        source_path = handle.name
    try:
        output = _run([
            sys.executable, str(ROOT / "scripts" / "soil_browser_eval.py"),
            "--expression-file", source_path, "--browser", browser, "--timeout", str(timeout),
        ], timeout + 30)
    finally:
        Path(source_path).unlink(missing_ok=True)
    receipt = json.loads(output)
    return _decode_browser_result(receipt["result"]), receipt


def decode_points(trail):
    points = trail.get("points") or []
    values = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) < 3:
            raise ValueError("trail point is not xyz")
        values.extend(float(point[i]) for i in range(3))
    return values


def encode_scene(raw, receipt, generated_at=None):
    trails_out = []
    all_points = []
    final_separation = None
    for trail in raw.get("trails") or []:
        points = decode_points(trail)
        count = len(points) // 3
        if count < 2:
            raise ValueError("trail needs at least two points")
        payload = struct.pack("<%df" % len(points), *points)
        item = {
            "id": str(trail.get("id") or "trail"),
            "label": str(trail.get("label") or trail.get("id") or "trail"),
            "color": "#2f6fed" if trail.get("id") == "reference" else "#d97706",
            "point-count": count,
            "positions-base64": base64.b64encode(payload).decode("ascii"),
            "encoding": "f32le-base64",
            "t0": 0.0,
        }
        trails_out.append(item)
        all_points.extend(points)
    xs, ys, zs = all_points[0::3], all_points[1::3], all_points[2::3]
    if not xs:
        raise ValueError("scene has no points")
    params = dict(raw.get("parameters") or {})
    dt = float(params.get("dt", 0.02))
    steps = int(params.get("steps", 0))
    probe = raw.get("probe") or {}
    final_separation = probe.get("final_separation")
    scene = {
        "schema": SCHEMA,
        "provider": raw.get("provider") or "soil:numerics@1.0.0",
        "title": "ChaosLab · twin Lorenz trails",
        "subtitle": "Lorenz-63, classical RK4, two nearby initial conditions",
        "source": "soil:numerics@1.0.0; numerics/lorenz-trails; classical RK4; no fitted Lyapunov exponent",
        "units": {"x": "dimensionless", "y": "dimensionless", "z": "dimensionless", "t": "dimensionless"},
        "parameters": params,
        "parameters-schema": [
            {"name": "sigma", "label": "σ", "type": "range", "min": 4, "max": 18, "step": 0.5, "value": params.get("sigma", 10), "unit": "dimensionless"},
            {"name": "rho", "label": "ρ", "type": "range", "min": 10, "max": 40, "step": 1, "value": params.get("rho", 28), "unit": "dimensionless"},
            {"name": "beta", "label": "β", "type": "range", "min": 1, "max": 5, "step": 0.1, "value": params.get("beta", 8 / 3), "unit": "dimensionless"},
            {"name": "epsilon", "label": "initial Δx", "type": "number", "min": 1e-9, "max": 1e-2, "step": 1e-6, "value": params.get("epsilon", 1e-3), "unit": "dimensionless"},
        ],
        "time": {"start": 0.0, "duration": max(dt * steps, dt), "dt": dt, "fps": 30, "loop": True},
        "camera": {"yaw": 0.62, "pitch": 0.36, "distance": 1.9, "zoom": 1.0, "fov_deg": 42,
                   "target": [(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2]},
        "bounds": {"x": [min(xs), max(xs)], "y": [min(ys), max(ys)], "z": [min(zs), max(zs)]},
        "trails": trails_out,
        "probe": {
            "indices": probe.get("indices") or [],
            "reference": probe.get("reference") or [],
            "perturbed": probe.get("perturbed") or [],
            "final_separation": final_separation,
        },
        "provenance": {
            "schema": "soil.trajectory3d.provenance.v1",
            "model": "lorenz-63",
            "integrator": "classical-rk4",
            "source": "lib/numerics.soil",
            "provider": raw.get("provider") or "soil:numerics@1.0.0",
            "generated_at": generated_at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "generation": {
                "backend": receipt.get("backend", "warm-browser-soil"),
                "engine": receipt.get("engine"),
                "engine_version": receipt.get("engine_version"),
                "elapsed_ms": receipt.get("elapsed_ms"),
                "source_sha256": hashlib.sha256(soil_expression(**{k: params.get(k) for k in ("sigma", "rho", "beta", "epsilon", "dt", "steps")}).encode()).hexdigest(),
                "wasm_sha256": (receipt.get("wasm") or {}).get("sha256"),
                "libs": receipt.get("libs") or [],
                "tend_context": receipt.get("tend_context"),
            },
            "numerical_equivalence": {
                "probe_count": len(probe.get("indices") or []) * 2,
                "final_separation": final_separation,
                "note": "probe values are the actual Soil RK4 states stored beside the compact buffers; browser validates buffer-vs-probe equality",
            },
        },
    }
    return scene


def verify_tend_context():
    tend = None
    for candidate in (os.environ.get("TEND_BIN"), "/home/ajmwagar/.local/bin/tend", "tend"):
        if not candidate:
            continue
        try:
            proc = subprocess.run([candidate, "context", "--check"], cwd=ROOT, capture_output=True, text=True, timeout=30)
        except (FileNotFoundError, subprocess.SubprocessError):
            continue
        tend = {"command": [candidate, "context", "--check"], "returncode": proc.returncode,
                "stdout": (proc.stdout or "").strip()[-1000:], "stderr": (proc.stderr or "").strip()[-1000:]}
        break
    if tend is None:
        lock = ROOT / "tend.lock.json"
        tend = {"mode": "static-fallback", "lock": str(lock.relative_to(ROOT)), "lock_sha256": hashlib.sha256(lock.read_bytes()).hexdigest() if lock.is_file() else None,
                "note": "tend binary unavailable; the pinned lock and library hashes are recorded from the browser evaluator"}
    return tend


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sigma", type=float, default=10.0)
    parser.add_argument("--rho", type=float, default=28.0)
    parser.add_argument("--beta", type=float, default=8 / 3)
    parser.add_argument("--epsilon", type=float, default=1e-3)
    parser.add_argument("--dt", type=float, default=0.02)
    parser.add_argument("--steps", type=int, default=600)
    parser.add_argument("--backend", choices=["browser", "loam"], default="browser")
    parser.add_argument("--browser", choices=["chromium", "webkit"], default="chromium")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    if not (args.steps >= 4 and args.steps <= 2000):
        parser.error("--steps must be within 4..2000")
    started = time.time()
    expression = soil_expression(args.sigma, args.rho, args.beta, args.epsilon, args.dt, args.steps)
    raw, receipt = evaluate_soil(expression, args.backend, args.timeout, args.browser)
    scene = encode_scene(raw, receipt)
    scene["provenance"]["generation"]["tend_context"] = verify_tend_context()
    scene["provenance"]["generation"]["generation_elapsed_s"] = round(time.time() - started, 3)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(scene, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True, "output": str(output), "bytes": output.stat().st_size, "schema": scene["schema"],
        "trails": [{t["id"]: t["point-count"]} for t in scene["trails"]],
        "duration": scene["time"]["duration"],
        "final_separation": scene["probe"]["final_separation"],
        "generation": scene["provenance"]["generation"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
