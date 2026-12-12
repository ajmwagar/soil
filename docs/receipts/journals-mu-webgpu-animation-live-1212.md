# WaveLab live visualization — cached-to-live

Date: 2026-12-12  
Marble: `journals-mu-webgpu-animation`  
Worktree: `/home/ajmwagar/work/journals-mu-webgpu-animation-1212`  
Commit: `74a275c`

## Cached result

`WaveLabAnimation.ipynb` remains the cached, kernel-free result. It carries a
poster and links to the self-contained WebGPU replay, 1080p MP4/WebM and GIF.
The scene is compact analytic parameters; there are no inline frame arrays.

## Live result

`WaveLabLive.ipynb` adds a live `MuWaveLabAnimation` widget with three typed
controls: wavelength, source separation and wave speed.

- Initial definitions are normal Soil functions in one cell.
- The reactive cell composes a compact `soil.field.scalar.animation.v1` scene.
- A parameter event emits the existing typed event and re-executes only the
  pure reactive source through the existing Loam image (`journals-sci-1212`)
  with the `soil-wavelab-live` kernel. No Python evaluator, second image or
  frame sequence is introduced.
- A failed recompute keeps the last good scene and marks it stale; it never
  replays a failed or mutating cell.
- The cached poster/replay remain visible when the kernel is stopped.

## Browser evidence

The live notebook was run in JupyterLab on the loopback secure-context origin
`http://127.0.0.1:8903` (isolated server, no broad restart), then interacted with
through real Playwright/Chromium.

Initial live evidence:

- actual mode: **WebGPU**
- adapter: **nvidia / ampere**, class **hardware**, fallback false
- framebuffer: **1006×360** at the notebook widget size; plot **830×258**
- live render timing: **p50 3.9 ms, p95 10.0 ms** over 60 samples
- typed controls: **3**

Parameter recompute through the existing Loam image:

- wavelength `0.020 → 0.030 m` changed the live scene and widget model;
  renderer remained `webgpu:nvidia`, status `ready`
- source separation `0.080 → 0.120 m` changed the live scene sources to
  `x=-0.06, +0.06`
- actual screenshots: `live-before-wavelength.png`,
  `live-after-wavelength.png`, `live-after-separation.png`

Cached-to-live cold check with no kernel:

- cached notebook image: **1**
- artifact links: **6**
- live widgets: **0**
- errors: **0**
- screenshot: `live-cold-no-kernel.png`

The public workbench path is:
`https://jupyter.fpl.dev/lab/tree/workbench/WaveLabLive.ipynb`.
Catalogue publication and branch push remain release-owner handoff. The live
hardware test used a secure loopback origin; the public IPv6 preview origin was
not used to claim WebGPU because it is not a secure context.

## Files

- `live-browser.json` — initial scene, adapter/backend, timing, parameter events
- `live-cold.json` — kernel-stopped cached result
- `executed/WaveLabLive.ipynb` — executed live notebook
- `workbench/WaveLabLive.ipynb` — deployed source copy
