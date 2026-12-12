# Mu/WaveLab WebGPU animation (bounded first cut)

Status: **isolated integration artifact; not promoted to the live Journals deployment.**

This slice adds one reusable animated scalar-field presenter beside the existing
SVG-first Mu/Present renderer. It does not change `mu_present.py`, the shared
kernel, the Mu gallery kernel, or any live deployment. Soil still owns the wave
model and scientific arrays; the browser owns presentation only.


## Next milestone: analytic GPU evaluation (2026-12-12)

The first cut sampled every frame in Soil and hit the interpreter step limit.
The next cut keeps the scene **compact**:

```text
model.kind          "two-source-interference@1"
model.evaluation    "wgsl-fragment"
model.sources[]     x, y, amplitude, phase (<= 8)
model.time          start_s, duration_s
model.wavelength_m  speed_m_s  regularization_m
model.probe         one bounded 5x5 Soil reference field
```

The scene is ~2 KB. It contains no per-frame float32 arrays and no frame images.
The fixed module WGSL evaluates the analytic field per fragment at the current
time; the Canvas2D fallback evaluates the same typed parameters locally. The
5×5 probe is retained only to cross-check Soil's `waves/interference-sum`
against the browser evaluator (maximum observed error ~1.6e-8).

Black Book was audited before choosing this path: the pinned Rust checkout has
rich numerical/robotics APIs but **no installed Spore, WIT or typed IPC
provider**, so there is no supported Black Book call surface to use here. The
scientific lane recorded that gap in
`docs/receipts/black-book-capability-audit-1212.md`.

The analytic generator uses `waves/interference-sum` with an explicit
`omega = k * speed` value because the current `waves/angular-frequency` helper
ignores its speed argument. That helper bug should be fixed by the science
library owner; this scene does not depend on the buggy helper.

### Measured second-cut evidence

- Chromium: actual WebGPU, NVIDIA RTX 3060 / `ampere`.
- 1080p scene benchmark: 60 Hz p50 ≈ 4.0 ms (p95 ≈ 9.9 ms); 30 Hz p50 ≈
  5.1 ms. Both are inside their frame budgets.
- 121 actual 1080p browser captures at 60 fps; MP4/WebM/GIF encoded with the
  existing ffmpeg path.
- Soil probe vs browser analytic evaluator: `ok`, max absolute error
  `1.63e-8` over 25 points.
- WebKit/Safari engine: actual `Canvas2D` fallback because `navigator.gpu` is
  absent.
- Cold replay works from the embedded scene without a kernel; public workbench
  copy is verified separately.

## Typed portable contract

`soil.field.scalar.animation.v1` is a bounded JSON document:

```text
schema        "soil.field.scalar.animation.v1"
provider      e.g. "soil:waves@1.0.0"
grid          nx, ny, x0, x1, y0, y1       (nx,ny <= 256)
playback      fps, loop
field         embedded soil.field.scalar.v1 metadata
frames[]      index, t, z-min, z-max, values-base64
units         x, y, z, t
z-min/z-max   scientific extrema across all frames
display       explicit color-clipping range + rule (optional)
```

`values-base64` is little-endian float32, row-major, exactly `nx*ny` values per
frame. All bounds are validated in both Python (`validate_scene`) and the browser
(`normalizeScene`) before any GPU work. Frame sequences are never written into
the notebook.

## Browser module

`integrations/jupyter/mu_wavelab_animation.js`:

- feature-detects `navigator.gpu`, `requestAdapter`, device and canvas context;
- renders the scalar field with a fixed module WGSL shader (no scene-supplied
  shader text, URL, credential or arbitrary code);
- uses the scientific arrays as an `r32float` texture and a fixed Viridis-style
  color map in the fragment shader;
- caps device pixel ratio at 2 and the framebuffer at 4096 in either dimension;
- has local play/pause, timeline scrub, frame step, hover cell readout, units and
  colorbar; no kernel call is needed once the scene is loaded;
- labels the actual backend (`WebGPU` + adapter vendor/architecture, or
  `Canvas2D fallback` + reason), never a software adapter as hardware;
- listens for `GPUDevice.lost` and switches to the same Canvas2D renderer;
- exposes timing samples and `readPixelsBase64()` for evidence.

`integrations/jupyter/mu_wavelab_animation_present.py` wraps the same contract in
an `anywidget` (`MuWaveLabAnimation`). The standalone replay
`scripts/build-wavelab-replay.py` embeds the scene and module into one HTML file,
so a saved notebook can link to a replay that works with the kernel stopped.

## Generation and media

`scripts/generate-wavelab-animation-scene.py` evaluates the existing
`lib/waves.soil` `waves/interference-field` function once per frame in the
isolated scientific kernel, then only transcodes the returned arrays to compact
float32 base64. It does not recompute the scientific field in Python.

`scripts/render-wavelab-media.py` drives the actual browser scene, captures the
poster and 1080p frames, records adapter/timing/device evidence, and invokes the
host's existing `ffmpeg` for MP4/WebM plus an optional compact GIF. Frames are
intermediate files, not notebook content.

## Reuse / non-overlap

- Wave model and typed scalar field: existing `lib/waves.soil` and
  `soil.field.scalar.v1`.
- Scalar presentation conventions: existing Mu/Present heatmap and the earlier
  bounded Mu WebGPU adapter/device-loss patterns.
- Native wgpu/Canvas/ChartGPU experiments were audited as prior art; this slice
  does not add a second native scene stack or modify their renderers.
- VFS artifacts use the existing Desktop content-addressed VFS and attachment
  manifest conventions.

## Explicit limitations

- The field is a linear analytic scalar wave model with cylindrical spreading;
  it is not a nonlinear fluid/CFD solve.
- The first cut uses a 25×25 grid and 40 frames at 24 fps, bounded by the
  existing Soil evaluation step limit.
- Color clipping is explicit (symmetric 1st–99th percentile) while the scientific
  extrema remain in `z-min`/`z-max`; the poster is a presentation view, not a
  lossless data export.
- WebGPU availability depends on the browser/OS. Chromium on this host reports a
  real NVIDIA adapter; Safari/WebKit may take the labeled Canvas2D fallback.
- The tested HTML replay is an authorized VFS artifact and local preview, not a
  claim of production Journals promotion or cross-principal access.
