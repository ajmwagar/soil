#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Generate a compact analytic WaveLab scene for GPU shader evaluation.

The single Soil cell returns the typed analytic parameters plus a bounded 5x5
probe field. It does not sample every animation frame, so the live interpreter
step budget is not the scene-resolution limit. The browser evaluates the same
analytic field per fragment in a fixed module WGSL shader.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

DEFAULT_KERNEL = "soil-mu-sci-1212"
SOURCE_EXPRESSION = r'''
(let ((sources
        (list (list (list :x -0.04) (list :y 0) (list :amplitude 0.012) (list :phase 0))
              (list (list :x 0.04) (list :y 0) (list :amplitude 0.012) (list :phase 0)))))
  (let ((k (waves/wavenumber 0.02))
        (omega (* (waves/wavenumber 0.02) 0.10)))
    (let ((probe (waves/field-sample
                   (lambda (x y) (waves/interference-sum sources x y 0.75 k omega))
                   -0.12 0.12 -0.12 0.12 5 5)))
    (json-encode
      (list
        (list :schema "soil.field.scalar.animation.v1")
        (list :provider (waves/provider))
        (list :title "WaveLab · GPU analytic interference")
        (list :subtitle "Fixed WGSL fragment evaluation; 2 sources; 60 fps; 2.0 s")
        (list :source "soil:waves@1.0.0; compact analytic parameters; fixed module WGSL")
        (list :units (list (list :x "m") (list :y "m") (list :z "normalized amplitude") (list :t "s")))
        (list :grid (list (list :nx 128) (list :ny 128)
                          (list :x0 -0.15) (list :x1 0.15)
                          (list :y0 -0.15) (list :y1 0.15)))
        (list :playback (list (list :fps 60) (list :loop #t) (list :duration_s 2.0)))
        (list :field (list (list :schema "soil.field.scalar.v1")
                           (list :provider (waves/provider))
                           (list :unit "normalized amplitude")))
        (list :model
          (list
            (list :kind "two-source-interference@1")
            (list :evaluation "wgsl-fragment")
            (list :sources sources)
            (list :wavelength_m 0.02)
            (list :speed_m_s 0.10)
            (list :wavenumber_rad_m (waves/wavenumber 0.02))
            (list :angular_frequency_rad_s (* (waves/wavenumber 0.02) 0.10))
            (list :regularization_m 0.005)
            (list :time (list (list :start_s 0.0) (list :duration_s 2.0)))
            (list :display (list (list :z-min -0.55) (list :z-max 0.55)
                                 (list :rule "explicit symmetric display clipping; analytic source singularity bounded by regularization")))
            (list :probe (list (list :t 0.75) (list :nx 5) (list :ny 5)
                               (list :x0 -0.12) (list :x1 0.12)
                               (list :y0 -0.12) (list :y1 0.12)
                               (list :values probe)))))
        (list :parameters
          (list (list :wavelength_m 0.02) (list :speed_m_s 0.10)
                (list :source_separation_m 0.08) (list :amplitude 0.012)
                (list :frames_per_second 60) (list :duration_s 2.0)))
        (list :source_expression
          "(waves/interference-sum sources x y t k omega); fixed WGSL fragment evaluation"))))))
'''


def execute_soil(kernel: str, code: str, timeout: float) -> str:
    from jupyter_client import KernelManager

    manager = KernelManager(kernel_name=kernel)
    manager.start_kernel()
    client = manager.client()
    client.start_channels()
    try:
        client.wait_for_ready(timeout=60)
        msg_id = client.execute(code)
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
        return result
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kernel", default=DEFAULT_KERNEL)
    parser.add_argument("--output", default="artifacts/wavelab-animation-1212/wavelab_gpu_scene.json")
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    started = time.time()
    scene = json.loads(execute_soil(args.kernel, SOURCE_EXPRESSION, args.timeout))
    scene["generation"] = {
        "kernel": args.kernel,
        "mode": "single bounded Soil cell; compact analytic parameters + 5x5 probe",
        "no_per_frame_interpreter_evaluation": True,
        "elapsed_s": round(time.time() - started, 3),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(scene, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "output": str(output),
        "bytes": output.stat().st_size,
        "schema": scene["schema"],
        "model": scene["model"]["kind"],
        "sources": len(scene["model"]["sources"]),
        "probe_values": len(scene["model"]["probe"]["values"]),
        "elapsed_s": scene["generation"]["elapsed_s"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
