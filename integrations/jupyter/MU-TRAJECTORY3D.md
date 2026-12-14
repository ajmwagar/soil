# Mu 3D trajectory presenter (`soil.trajectory3d.scene.v1`)

Status: **isolated integration artifact, local preview only.** It reuses the
existing Mu/Journals WebGPU patterns and the existing warm browser Soil runtime;
it does not add a second scene stack, a second evaluator, or a streaming service.

## Contract

`soil.trajectory3d.scene.v1` is a bounded JSON document:

```text
schema          soil.trajectory3d.scene.v1
provider        e.g. soil:numerics@1.0.0
title/subtitle  presentation text
units           x, y, z, t
parameters      typed scientific parameters (sigma, rho, beta, epsilon, dt, steps)
parameters-schema  bounded local controls (range/number, min/max/step/value/unit)
provenance      model, integrator, source, generation engine/library hashes
time            start, duration, dt, fps, loop
camera          yaw, pitch, distance, zoom, fov_deg, target
bounds          x/y/z scientific extrema
trails[]        id, label, color, point-count, positions-base64, t0, encoding
probe           bounded Soil sample indices/points + final separation
```

`positions-base64` is little-endian float32, three values per point. The scene is
capped at 8 trails and 4096 points per trail; the browser rejects misaligned
buffers, non-finite values and out-of-range grids before any GPU work. A scene
can never supply WGSL, a URL, a credential or executable code.

The `probe` values are actual Soil RK4 states stored beside the compact buffers.
`api.validateProbe()` compares the buffers against those states and reports the
maximum absolute error; it is a numerical-equivalence check, not a second model.

## Browser module

`mu_trajectory3d.js`:

- decodes the compact buffers once and draws both line strips and point lists with
  separate GPU buffers and a fixed module WGSL shader (`LINE_WGSL`) on WebGPU;
- uses a real WebGL2 line renderer when WebGPU is unavailable, then a labeled
  Canvas2D renderer; device loss switches to the same fallback;
- provides local orbit (drag), pan (shift/right drag), wheel zoom, play/pause,
  timeline scrub, frame step, reset, current-point marker and a bounded optional
  visible trail length;
- draws actual `z(t)` and separation `log₁₀|Δ(t)|` plots from the same compact
  buffers, without a kernel round trip;
- draws axes, bounds, legend, units and parameters on an overlay canvas;
- caps device pixel ratio at 2 and the framebuffer at 4096 in either dimension;
- exposes `evidence()` with the actual backend, adapter vendor/architecture,
  software-adapter flag, startup/timing samples and probe validation;
- exposes `replaceScene()` for a live recompute, preserving time/camera/trail
  length; exposes `evidence()` with the actual backend, adapter class, line/point
  buffer flags, charts and final separation;
- reports fallback reasons instead of claiming a GPU that is not present.

## Python widget and static fallback

`mu_trajectory3d_present.py` wraps the same contract in an anywidget
(`MuTrajectory3D`, renderer version `0.2.0`). `mu_trajectory3d_static.py`
produces the deterministic SVG/PNG/text fallback used in saved notebook output.
The saved notebook does **not** depend on a widget model: a cold reopen shows the
static isometric poster and the typed scene MIME.

## Recompute bridge

`mu_trajectory3d_bridge.py` reuses two existing paths:

1. **warm browser Soil** — `scripts/soil_browser_eval.py` loads the shipped
   `site/repl` WASM evaluator with `core/prelude.soil`, `core/json.soil` and
   `lib/numerics.soil`, then evaluates `numerics/lorenz-trails`. The browser does
   the RK4 integration; Python only transcodes the returned xyz arrays.
2. **Loam image** — `loamd image eval` through the existing
   `loam_image_kernel.execute_image` bridge, for hosts where the native provider
   is the available path.

Both are bounded by a timeout and a cancellation event. A failed or cancelled
recompute returns the last-good scene with an explicit `stale-last-good` status
and the error; it does not fabricate a fresh plot. Source/library/WASM hashes are
recorded in the scene provenance.

## Generation and media

```sh
python3 scripts/generate-lorenz-trajectory-scene.py \
  --steps 600 --dt 0.05 \
  --output artifacts/journals-chaoslab-3d-webgpu-1212/lorenz_trajectory_scene.json
python3 scripts/build-trajectory3d-replay.py
python3 scripts/render-trajectory3d-media.py --seconds 8
```

The media script captures actual Chromium screenshots of the shipped renderer,
records WebGPU readback and timing, captures the actual WebKit engine fallback,
and invokes the existing host `ffmpeg` for MP4/WebM/GIF. The standalone replay
embeds the scene and renderer and needs no kernel, Jupyter server or network.

## Limits

- Lorenz-63 is a dimensionless canonical flow; the trails are not a forecast and
  the measured separation is not a fitted Lyapunov exponent.
- WebGPU availability is browser/OS dependent. WebKit on this host has no
  `navigator.gpu`, so its qualification is an actual WebGL2 fallback, not a
  Safari WebGPU claim.
- The live preview kernelspec/module path is host-local preview infrastructure,
  not a production Journals promotion.
- No BLE, RNG, RL or evaluation-crate work is part of this graphics lane.
