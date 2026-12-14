# WaveLab scientific plot layout correction

Date: 2026-12-13 (Agora One lane `journals-mu-webgpu-layout-1212`)  
Renderer: `MuWaveLabAnimation 0.3.0`  
Branch: `feat/journals-mu-webgpu-layout-1212`  
Worktree: `/home/ajmwagar/work/journals-mu-webgpu-layout-1212`  
Base: `d61f88c` (includes qualified `74a275c` / `82b5e10` and the shared interaction fixes)  
Code commit: `9c19aa5` (merged ChaosLab lane `a90dcaa`; no ChaosLab file was overwritten)

## Defect and fix

The deployed scalar-field renderer stretched every domain into the available canvas
rectangle independent of the scientific x/y units. Equal ±0.15 m domains therefore
rendered as a wide shallow band, with a fixed large top margin and a white widget
surface inside a dark notebook.

The reusable renderer now:

1. computes the plot rectangle from the domain aspect (`dx/dy`);
2. preserves **equal physical units per pixel on both axes** by default;
3. renders a centered square for equal extents and the correct responsive aspect
   for unequal extents;
4. fits the wrapper height to that aspect at the current width, removing the tall
   empty band above and below a narrow square plot;
5. uses compact responsive margins, tick labels, colorbar and control rows;
6. detects the actual Jupyter/browser theme (`data-jp-theme-light`, dark body
   classes, `prefers-color-scheme`, computed background) and themes the widget,
   canvas clear color and overlay;
7. keeps the existing DPR cap 2 / framebuffer cap 4096 and reports the actual
   framebuffer and pixels-per-unit;
8. maps pointer coordinates through the CSS plot rectangle, so hover/readout stays
   correct after resize and on unequal domains;
9. rebuilds the standalone replay from the same shipped module (the old replay
   builder left `default {` behind with the 0.3.0 module).

## Actual browser and live-notebook qualification

Browser: Chromium 159, actual WebGPU adapter NVIDIA/ampere hardware. The live
notebook was exercised through a secure loopback proxy (`127.0.0.1:8899` →
IPv6 preview Jupyter). The public IPv6 origin is not a secure context, so it
correctly reports the labeled Canvas2D fallback; WebGPU claims below are from the
secure loopback origin.

| Surface | Viewport | Plot | Pixels per unit | Result |
|---|---|---:|---:|---|
| standalone replay, dark | 1440×1000 | 558×558 CSS / 1116×1116 fb | 3720 / 3720 | square, equal units |
| standalone replay, dark | 480×900 | 356×356 CSS / 712×712 fb | 2373.33 / 2373.33 | square, equal units |
| live WaveLabLive, dark | 1440×1000 | 558×558 CSS / 1116×1116 fb | 3720 / 3720 | WebGPU, equal units |
| live WaveLabLive, dark, after resize | 760×1000 | 296×296 CSS / 592×592 fb | 1973.33 / 1973.33 | WebGPU, pointer center correct |

Other measured live evidence:

- GPU render timing: p50 0.1 ms, p95 0.3 ms over 60 samples.
- Local slider input-to-paint: p95 17.6 ms over 31 actual drag inputs.
- One authoritative Loam recompute per drag; remote latency 58.2 ms; applied 1,
  stale ignored 0.
- Animation advanced during the run (time 0.866 s, frame 52/121).
- Soil 5×5 probe validation: `ok`, max absolute error `1.6297809463106105e-08`.
- Theme dark and light both verified; no page errors.
- The remaining long tasks are Jupyter notebook/UI work, not the renderer's
  per-frame path; the local analytic paint path stayed inside one 60 Hz frame.

Artifacts: `artifacts/journals-mu-webgpu-layout-1212/` (wide/narrow dark, light,
parameter and hover screenshots, standalone and live browser JSON, replay, scene,
logs, source copies).

## Deployment and versioning

- The shared `soil-wavelab-live` kernelspec now points at this worktree and at an
  isolated Loam image socket `/home/ajmwagar/tmp/loam-layout-1212/loamd.sock`
  with this worktree's Tend context. Existing kernels were not restarted; a new
  kernel picks up the renderer.
- Versioned workbench release: `workbench/releases/20261213T0230Z/WaveLabLive.ipynb`.
- Versioned assets: `workbench/wavelab-layout-1212/`.
- The pre-existing `workbench/WaveLabLive.ipynb` was **not** overwritten because
  its deployed bytes differ from the catalog hash and may contain user edits.
- No broad Jupyter restart, no user notebook/session reset, no secret or
  production-promotion claim.

## Coordination

The ChaosLab GPU worker (`3cc640e2…`) was notified before work and merged its
lane (`a90dcaa`) into this branch; the shared `lib/numerics.soil` closing-form
repair was consumed rather than duplicated. Release owner `262ea530…` was sent
the branch/worktree and commit handoff. The layout helper is generic scalar-field
code and can be reused by other Mu 2D presenters; the 3D trajectory presenter is
not modified here.

## Limits

- This is an analytic linear scalar interference field, not a nonlinear CFD solve.
- WebGPU is available only in a secure browser context; the public IPv6 preview
  origin is not one.
- The versioned workbench release is additive; production promotion/push remains
  release-owner work.
