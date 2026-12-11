# Mu Present WebGPU renderer (bounded integration)

Status: **integration branch only; not promoted to the live Journals deployment.**

This branch adds a reusable WebGPU presentation backend for the existing typed
`soil.mu.plot.v1` contract. Soil still computes the spec; the browser renderer only
draws it and reports pointer events.

## API

```python
from mu_webgpu_present import MuWebGpuPresent

widget = MuWebGpuPresent(spec=soil_spec)  # same spec as MuPresent
```

Set `MU_RENDERER=webgpu` on a `soil-mu-gallery` kernelspec to make
`MuGalleryKernel` instantiate `MuWebGpuPresent` instead of the SVG `MuPresent`.
No Soil library or presentation contract changes are required.

Browser module: `integrations/jupyter/mu_webgpu.js`

- `mount(el, spec, {onEvent})` → reusable renderer API
- `api.mode` → `webgpu` or `fallback`
- `api.adapterInfo` → real adapter vendor/architecture
- `api.renderFrame()` → render and await GPU completion
- `api.pickAt(clientX, clientY)` → stable datum hit or null
- `api.screenPoint(x, y)` → current screen position for a datum
- `api.reset()` → reset view
- events: `hover`, `click`, `zoom`, `reset` with
  `{schema:"mu.present.event.v1", kind, id, label, series, index, x, y, ts}`

Stable IDs: use `point.id` when present; otherwise `<series name>:<point index>`.
Selection is model state, so it survives spec redraws and linked table clicks.

## Interaction / presentation

- line and scatter marks drawn by WebGPU
- crisp axes, ticks, legend, tooltip and selection ring in an SVG overlay
- hover picking with a spatial grid
- click selection with stable datum IDs
- wheel zoom, drag pan, reset
- responsive `ResizeObserver` sizing, device-pixel-ratio capped at 2
- automatic SVG fallback when `navigator.gpu`/adapter/context is unavailable

## Measured browser benchmark

Host: `agora-one`, NVIDIA RTX 3060, Chrome for Testing 159.0.8154.6, headful
Chromium on X11 `:98`, Vulkan/ANGLE, adapter reported `vendor=nvidia`,
`architecture=ampere`. Harness: `mu_webgpu_bench.html`; raw data:
`mu_webgpu_bench.json`.

Frame time is the median of 5 frames after one warm-up frame, measured around
draw + submit + `onSubmittedWorkDone()` (CPU + GPU completion). Hover is the
p50/p95 of 40 synchronous spatial-grid picks. All cases reported `mode=webgpu`.

| kind | points | median frame | frame range | hover p50 | hover p95 |
|---|---:|---:|---:|---:|---:|
| scatter | 10,000 | 2.3 ms | 2.1–8.9 ms | 0.4 ms | 0.8 ms |
| scatter | 100,000 | 4.7 ms | 3.9–11.8 ms | 4.7 ms | 6.4 ms |
| scatter | 1,000,000 | 12.1 ms | 6.1–22.1 ms | 28.2 ms | 31.6 ms |
| line | 20,000 (2×10k) | 1.6 ms | 1.5–10.2 ms | 0.4 ms | 0.8 ms |
| line | 200,000 (2×100k) | 2.1 ms | 1.9–10.2 ms | 3.6 ms | 4.7 ms |
| line | 2,000,000 (2×1m) | 4.7 ms | 4.2–10.0 ms | 27.7 ms | 37.5 ms |

Real browser interaction evidence (headful X11 capture): line+scatter rendering,
hover tooltip `s1:5500`, selected datum ring, zoom/pan/reset. Playwright CDP
screenshots do not capture the WebGPU canvas reliably; the receipt therefore uses
X11 capture alongside the benchmark JSON.

## Limitations

- WebGPU line strips are 1 device pixel wide; thick lines are not implemented.
- Hover picking is CPU spatial-grid selection, not GPU ID-buffer picking. The 1M
  case is ~28 ms p50 on this host and is the practical interactive ceiling.
- Scatter marks are instanced screen-space quads; no anti-aliased circles.
- SVG fallback supports the same interaction but is not intended for 1M points.
- Heatmap/contour/bars-specific GPU geometry are not implemented; unsupported
  kinds currently take the line/scatter path.
- No production promotion, no live Journals URL change, no auth/router change.

## Verification

```bash
node --experimental-default-type=module --check integrations/jupyter/mu_webgpu.js
PYTHONPATH=integrations/jupyter \
  /home/ajmwagar/swiss-watch/jupyter-preview/venv/bin/python \
  -m unittest integrations/jupyter/tests/test_mu_webgpu_present.py -v
```

Browser harness (from this directory, with a secure-context local HTTP server):

```bash
python3 -m http.server 8093 --bind 127.0.0.1
# http://127.0.0.1:8093/mu_webgpu_bench.html?n=100000&kind=scatter
```

The scratch Jupyter wiring used for testing is intentionally outside this branch:
kernel `soil-mu-webgpu` with `MU_RENDERER=webgpu`, `PYTHONPATH=integrations/jupyter`,
and the existing `journals-mu` Loam image. It was not promoted to `jupyter.fpl.dev`.

## Mu Interactive Gallery (2026-12-09)

`journals/MuGallery.ipynb` is the gallery Journal. It uses the same typed
`soil.mu.plot.v1` contract and the same `mu_webgpu.js` module as the existing
Mu Preview; it does not add a second renderer. The Soil library adds four
compact gallery specs in `lib/mu.soil` (`line`, `scatter`, `bars`, `function`)
with no table payload, so the frame keeps quiet chrome and the hover crosshair
carries the datum.

Renderer changes are additive: CSS-variable light/dark tokens, compact
crosshair tooltip, keyboard pan/zoom/select/reset, SVG bars, and a side table
that appears only when a spec supplies `table` rows. Bar marks use SVG by
design; WebGPU remains for line/function/scatter.
