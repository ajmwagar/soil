# WaveLab WebGPU animation — bounded first cut

Date: 2026-12-12  
Marble: `journals-mu-webgpu-animation`  
Branch: `feat/journals-mu-webgpu-animation-1212`  
Base: `5300bcc` (`feat/journals-scientific-showcase-1212`)  
Commit: `29868aa3a085054b6c9f6034553b4466fc50aa29`  
Worktree: `/home/ajmwagar/work/journals-mu-webgpu-animation-1212`

## Scope actually delivered

- Typed portable contract `soil.field.scalar.animation.v1`, validated in Python
  and in the browser before any GPU work.
- Real Chromium WebGPU scalar-field rendering with a fixed module WGSL shader.
  Scene JSON never supplies shader source, URLs, credentials or executable code.
- High-DPI sizing capped at DPR 2 and 4096 px in either framebuffer dimension.
- Local play/pause, timeline scrub, frame step, hover cell/units and colorbar.
  No kernel call is needed to replay, scrub or hover a loaded scene.
- Explicit backend label and actual adapter metadata; missing adapter/context or
  `GPUDevice.lost` switches to the same Canvas2D scene with the reason shown.
- Three self-contained replay paths: widget scene, standalone HTML with embedded
  scene+renderer, and the executed notebook poster/artifact links.
- Soil-computed field arrays: existing `lib/waves.soil`
  `waves/interference-field`, 25×25 grid, 40 frames at 24 fps. Python only
  transcodes the returned values to little-endian float32 base64.
- VFS persistence: typed scene, posters, replay, MP4/WebM/GIF, browser/media
  receipts, logs, source and executed notebook.
- 1080p MP4 and WebM plus a compact 640px GIF encoded through the host's existing
  `ffmpeg`; sizes and ffprobe metadata are in `media-receipt.json`.

## Audit / reuse (no duplicate scene stack)

- Reused `soil.field.scalar.v1` and `lib/waves.soil` from the scientific showcase
  (`e33be4e`, task `soil-aicv`, parent `journals-scientific-showcase`).
- Reused the existing Mu/Present scalar heatmap semantics and the earlier bounded
  Mu WebGPU adapter/device/fallback patterns; did **not** edit `mu_present.py`,
  the Mu gallery kernel, or the shared scientific kernel.
- Audited prior ChartGPU/Soil REPL receipts (`chartgpu-soil-live`) and native
  `soil-scene-gpu`/wgpu/Canvas work as prior art. This slice does not add or
  modify a native scene renderer.
- Reused existing VFS content-addressed stores and `tools/devex/media_fetch.py`
  artifact conventions; no second VFS or media registry.
- Coordination: the requested handles `de601695` / `3114c95f` were not present as
  Marbles issue IDs in the authorized books. Matching live records were
  `journals-persistent-mu-output-p0` (P0 saved outputs) and `soil-aicv` /
  `journals-scientific-showcase-1212` (science). No changes were made to their
  worktrees, notebooks, kernels, or images.

## Actual GPU/browser evidence

Host: `agora-one`, NVIDIA RTX 3060, driver `595.99.02`, Vulkan/ANGLE. Chromium
was Playwright/Chrome for Testing chromium 1255 in headless mode.

- Chromium actual mode: `webgpu`; adapter vendor `nvidia`, architecture
  `ampere`; GPU pixel readback was 10,188,800 bytes.
- 1080p capture: framebuffer 1920×995 (the remainder is the local control bar),
  bounded by the 4096 cap; median render 3.7 ms, p95 31.9 ms over 49 samples.
- High-DPI browser test: device scale factor 2; framebuffer stayed at or below
  the declared cap and at least CSS size.
- Device loss test: `device.destroy()` triggered the lost handler; actual mode
  became `fallback` with a non-empty reason and the same scene stayed interactive.
- WebKit/Safari-engine test: actual mode `fallback`, reason `navigator.gpu is
  absent`. This is **not** a Safari WebGPU success claim.
- Cold replay: standalone HTML embeds the scene and module, so replay works with
  no Jupyter kernel and no network fetch.

Media measured from actual browser captures:

| Artifact | Bytes | Probe |
|---|---:|---|
| `wavelab-animation-1080p.mp4` | 701,099 | H.264, 1920×1080, 24 fps, 40 frames |
| `wavelab-animation-1080p.webm` | 292,845 | VP9, 1920×1080, 24 fps |
| `wavelab-animation-640.gif` | 1,337,808 | GIF, 640×360, 12 fps preview |
| `poster.png` | 41,417 | 1920×1080 PNG |
| `poster-hover.png` | 48,391 | actual hover/tooltip capture |

## Tests

- New contract tests: 5/5 OK.
- New Chromium+WebKit browser tests: 3/3 OK.
- Full integration test discovery: **131 tests OK, 24 skipped**.
- Logs: `logs/contract-tests.log`, `logs/browser-tests.log`,
  `logs/all-integration-tests.log`, `logs/webkit-mode.json`.

## VFS evidence (authorized FPL Desktop)

Principal: `avery@fpl.dev`; Desktop: `fpl`; scope: `journal:WaveLabAnimation` +
`artifacts:read`.

- Scene/arrays: `vfs://fpl/artifacts/journals-mu-webgpu-animation-1212/wavelab_scene.json`
  `blake3:ff665cd07c5c09c0e181442295a1a880e7e612399a5c0635a735a90c1eb6c0ac`
- Standalone replay: `blake3:452a576e7f517bb8f0ec4bbf273464058ce47dc452ce1ab30f9c3659891288e2`
- Poster: `blake3:be35a7fd593d70db9cd20a649dffb7fa6ea7a0a75d9d0981144d4db2eb77b294`
- Hover poster: `blake3:3984161947b7e09795dec7d3a6be0a1e04abc4e993270e7b3d9a6560236f3972`
- MP4: `blake3:9d6482718505e7fbcc4a21db69895876232328dc2c7568eff973f5791bbc97fc`
- WebM: `blake3:9dbc8755394f971d26912a6607838d27b9120da05b90ee6b2770efca1c4f2152`
- GIF: `blake3:4beeff60400819bfda799669a2174b1ae3e8187160272c420d8a2b6fcbef6f03`
- Executed notebook: `blake3:497592dfe4352f6f184e02d1f222bae790bc5e8e03164eb22af02c2bf07ae50a`
- Attachment manifest: `vfs://fpl/artifacts/journals-mu-webgpu-animation-1212/VFS-MANIFEST.json`
  (final content id is recorded in `attachments.json`, which hashes the manifest).
- Browser matrix: `blake3:34804700980e24e1c69381c5a0e1ba8590da8381a61bbe83e7e1e7b56a9268d5`
- Test/evidence logs are listed in the manifest.
- Browser/media receipt: `blake3:3ca97ed85271ad5adc64fd83530207680d5315fe2bba9898e9f8814168558011`.

Notebook source: `integrations/jupyter/journals/WaveLabAnimation.ipynb`.  
Stable route in the catalog: `https://jupyter.fpl.dev/lab/tree/workbench/WaveLabAnimation.ipynb`
— recorded as the target link, **not claimed as a deployed/verified production
URL** in this lane. The executed artifact above is the verified notebook receipt.

Local isolated preview verification: the executed notebook and its
`workbench/wavelab-animation-1212/` poster/replay/media assets were copied into
the existing preview root without restarting it. The authenticated contents API
returned notebook 61,178 bytes, replay 171,582 bytes and poster 41,417 bytes at
`workbench/WaveLabAnimation.ipynb`. This is a real local preview link, still not
a production promotion or public-URL claim.

## Honest limitations

- The field is a linear analytic scalar wave model with cylindrical spreading,
  not a nonlinear free-surface/CFD simulation.
- The first cut uses 25×25/40 frames because the existing Soil evaluator step
  budget rejects a single 31×31 field. Frames are generated one Soil cell at a
  time, then only transcoded in Python.
- Display colors use explicit symmetric 1st–99th percentile clipping while the
  scientific extrema remain in `z-min`/`z-max`.
- Chrome/Chromium is actual WebGPU on a hardware adapter here. Safari/WebKit is
  actual fallback in this environment; no Safari WebGPU claim is made.
- No production deployment, broad restart, shared-kernel mutation, new secret,
  cross-principal artifact, or paid compute was performed.
