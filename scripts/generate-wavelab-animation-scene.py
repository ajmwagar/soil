#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Generate a bounded WaveLab animation scene with the existing Soil waves lib.

The numerical work is a normal Soil REPL cell using ``lib/waves.soil``. Python
only transcodes the returned flat number arrays into little-endian float32
base64 so the portable scene stays compact and directly uploadable to WebGPU.
It never recomputes the field.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

DEFAULT_KERNEL = "soil-mu-sci-1212"
DEFAULTS = {
    "nx": 25, "ny": 25, "x0": -0.15, "x1": 0.15, "y0": -0.15, "y1": 0.15,
    "wavelength": 0.02, "speed": 0.10, "fps": 24, "frames": 40,
    "separation": 0.08, "amplitude": 0.012,
}

FRAME_EXPRESSION = r'''
(let ((sources
        (list (list (list :x (- 0 (/ SEPARATION 2))) (list :y 0) (list :amplitude AMPLITUDE) (list :phase 0))
              (list (list :x (/ SEPARATION 2)) (list :y 0) (list :amplitude AMPLITUDE) (list :phase 0)))))
  (let ((f (waves/interference-field sources NX NY X0 X1 Y0 Y1 WAVELENGTH SPEED (/ INDEX FPS))))
    (json-encode
      (list (list :index INDEX) (list :t (/ INDEX FPS))
            (list :z-min (field f :z-min)) (list :z-max (field f :z-max))
            (list :values (field f :values))))))
'''

def execute_frames(kernel: str, expressions: list[str], timeout: float) -> list[dict]:
    from jupyter_client import KernelManager

    manager = KernelManager(kernel_name=kernel)
    manager.start_kernel()
    client = manager.client()
    client.start_channels()
    results: list[dict] = []
    try:
        client.wait_for_ready(timeout=60)
        for expression in expressions:
            msg_id = client.execute(expression)
            result = None
            deadline = time.time() + timeout
            while time.time() < deadline:
                message = client.get_iopub_msg(timeout=5)
                if message["parent_header"].get("msg_id") != msg_id:
                    continue
                kind = message["header"]["msg_type"]
                if kind == "status" and message["content"].get("execution_state") == "idle":
                    break
                if kind in ("execute_result", "display_data"):
                    data = message["content"].get("data", {})
                    result = data.get("text/plain") or data.get("application/json")
                if kind == "error":
                    raise RuntimeError(message["content"].get("evalue") or message["content"])
            if not result:
                raise RuntimeError("Soil cell produced no result")
            results.append(json.loads(result))
        return results
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)


def encode_scene(raw: dict, frame_records: list[dict]) -> dict:
    nx = int(raw["grid"]["nx"])
    ny = int(raw["grid"]["ny"])
    expected = nx * ny
    frames = []
    z_min, z_max = float("inf"), float("-inf")
    for index, frame in enumerate(frame_records):
        values = frame.get("values")
        if not isinstance(values, list) or len(values) != expected:
            raise ValueError(f"frame {index} does not contain {expected} values")
        numbers = [float(v) for v in values]
        z_min = min(z_min, min(numbers))
        z_max = max(z_max, max(numbers))
        payload = base64.b64encode(
            __import__("struct").pack("<%df" % expected, *numbers)
        ).decode("ascii")
        frames.append({
            "index": index,
            "t": float(frame.get("t", index / float(raw["playback"]["fps"]))),
            "z-min": float(frame.get("z-min", min(numbers))),
            "z-max": float(frame.get("z-max", max(numbers))),
            "values-base64": payload,
            "encoding": "f32le-base64",
        })
    scene = dict(raw)
    scene["frames"] = frames
    scene["z-min"] = z_min
    scene["z-max"] = z_max
    # Color clipping is explicit and separate from the scientific extrema.
    finite = sorted(values for frame in frames for values in [0]) if False else None
    all_values = []
    for frame in frame_records:
        all_values.extend(float(v) for v in frame["values"] if float(v) == float(v))
    all_values.sort()
    if all_values:
        lo = all_values[int((len(all_values) - 1) * 0.01)]
        hi = all_values[int((len(all_values) - 1) * 0.99)]
        clip = max(abs(lo), abs(hi), 1e-6)
        scene["display"] = {"z-min": -clip, "z-max": clip, "rule": "symmetric 1st..99th percentile color clipping; scientific extrema retained in z-min/z-max"}
    scene["bytes"] = {"values": len(frames) * expected * 4, "frames": len(frames), "grid": [nx, ny]}
    return scene


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kernel", default=DEFAULT_KERNEL)
    parser.add_argument("--output", default="artifacts/wavelab-animation-1212/wavelab_scene.json")
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    d = DEFAULTS
    expressions = []
    for index in range(d["frames"]):
        expressions.append(FRAME_EXPRESSION
            .replace("SEPARATION", repr(d["separation"]))
            .replace("AMPLITUDE", repr(d["amplitude"]))
            .replace("NX", str(d["nx"])).replace("NY", str(d["ny"]))
            .replace("X0", repr(d["x0"])).replace("X1", repr(d["x1"]))
            .replace("Y0", repr(d["y0"])).replace("Y1", repr(d["y1"]))
            .replace("WAVELENGTH", repr(d["wavelength"])).replace("SPEED", repr(d["speed"]))
            .replace("INDEX", str(index)).replace("FPS", str(d["fps"])))
    records = execute_frames(args.kernel, expressions, args.timeout)
    raw = {
        "schema": "soil.field.scalar.animation.v1",
        "provider": "soil:waves@1.0.0",
        "title": "WaveLab · two-source interference over time",
        "subtitle": f'Analytic cylindrical scalar field; fixed {d["nx"]}×{d["ny"]} grid, {d["frames"]} frames at {d["fps"]} fps',
        "source": "soil:waves@1.0.0; two-source interference; linear scalar model; no GPU computation",
        "units": {"x": "m", "y": "m", "z": "normalized amplitude", "t": "s"},
        "grid": {"nx": d["nx"], "ny": d["ny"], "x0": d["x0"], "x1": d["x1"], "y0": d["y0"], "y1": d["y1"]},
        "playback": {"fps": d["fps"], "loop": True},
        "field": {"schema": "soil.field.scalar.v1", "provider": "soil:waves@1.0.0", "unit": "normalized amplitude"},
        "frames": records,
        "parameters": {"wavelength_m": d["wavelength"], "speed_m_s": d["speed"],
                       "source_separation_m": d["separation"], "amplitude": d["amplitude"],
                       "x_m": [d["x0"], d["x1"]], "y_m": [d["y0"], d["y1"]],
                       "frames": d["frames"], "fps": d["fps"]},
        "source_expression": f"(waves/interference-field sources {d['nx']} {d['ny']} {d['x0']} {d['x1']} {d['y0']} {d['y1']} {d['wavelength']} {d['speed']} (/ i {d['fps']}))",
    }
    scene = encode_scene(raw, records)
    output.write_text(json.dumps(scene, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "output": str(output),
        "bytes": output.stat().st_size,
        "grid": scene["grid"],
        "frames": len(scene["frames"]),
        "fps": scene["playback"]["fps"],
        "z": [scene["z-min"], scene["z-max"]],
        "display_z": [scene.get("display", {}).get("z-min"), scene.get("display", {}).get("z-max")],
        "soil_elapsed_s": round(time.time() - started, 3),
        "kernel": args.kernel,
    }, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"generate-wavelab-animation-scene: {error}", file=sys.stderr)
        raise SystemExit(1)
