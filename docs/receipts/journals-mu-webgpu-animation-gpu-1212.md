# WaveLab GPU-analytic animation — next milestone

Date: 2026-12-12  
Marble: `journals-mu-webgpu-animation`  
Branch: `feat/journals-mu-webgpu-animation-1212`  
Base: `5300bcc` (`feat/journals-scientific-showcase-1212`)  
Commit: `74a275c`  
Worktree: `/home/ajmwagar/work/journals-mu-webgpu-animation-1212`

## Step-limit resolution

The first cut sampled every frame in Soil and hit the interpreter step budget.
This milestone does **not** raise the budget. It replaces per-frame sampling with
a compact analytic scene:

```text
schema          soil.field.scalar.animation.v1
model.kind      two-source-interference@1
model.evaluation wgsl-fragment
model.sources   x, y, amplitude, phase (2 sources here, <= 8)
model.time      start_s, duration_s
model.wave      wavelength_m, speed_m_s, regularization_m
model.probe     one bounded 5x5 Soil reference field
```

The generated scene is **2,053 bytes**, not a frame sequence or a large float32
array. One bounded Soil cell returns the compact parameters and probe in ~1.7 s.
The browser evaluates the analytic field per fragment at the current time in a
fixed module WGSL shader; the Canvas2D fallback evaluates the same typed
parameters locally. There is no arbitrary scene-supplied WGSL.

Soil probe vs browser evaluator:

```text
ok: true
max_abs_error: 1.6297809463106105e-08
points: 25
t: 0.75 s
```

Black Book was audited as the alternative. The pinned Rust checkout has rich
numerical/robotics APIs but **no installed Spore, WIT, typed IPC or Loam
provider**, so there is no supported Black Book call surface to use. The audit
is preserved alongside this receipt.

During this work we found that the current `waves/angular-frequency` helper
ignores its `speed` argument. The GPU scene generator therefore uses
`waves/interference-sum` with an explicit corrected `omega = k * speed` for the
probe. The science library owner should fix the helper; this scene does not
depend on the buggy path. No shared library file was changed in this lane.

## Actual GPU/backend timing

Host: `agora-one`, NVIDIA RTX 3060, driver `595.99.02`, Vulkan/ANGLE,
Playwright/Chrome for Testing chromium 1255, headless.

- Chromium actual mode: `webgpu`; adapter `nvidia` / `ampere`.
- GPU readback: 10,188,800 bytes.
- 1080p frame benchmark:
  - 60 Hz: p50 **4.0 ms**, p95 **9.9 ms**, max 13.4 ms, budget 16.67 ms → within budget.
  - 30 Hz: p50 **5.1 ms**, p95 **8.9 ms**, max 10.3 ms, budget 33.33 ms → within budget.
- 121 actual 1080p browser captures at 60 fps; median capture render 4.3 ms.
- WebKit/Safari engine: actual `Canvas2D` fallback because `navigator.gpu` is
  absent. This is not a Safari WebGPU claim.
- Device-loss test: `device.destroy()` switched to labeled Canvas2D fallback and
  the same scene stayed interactive.

Media measured from actual captures through the existing ffmpeg path:

| Artifact | Bytes | Probe |
|---|---:|---|
| `wavelab-animation-1080p.mp4` | 1,210,199 | H.264, 1920×1080, 60 fps, 121 frames |
| `wavelab-animation-1080p.webm` | 482,797 | VP9, 1920×1080, 60 fps |
| `wavelab-animation-640.gif` | 2,190,659 | 640×360 compact preview |
| `poster.png` | 749,184 | 1920×1080 actual WebGPU capture |
| `poster-hover.png` | 750,362 | actual hover/tooltip capture |
| `notebook-poster.png` | 318,633 | 960×540 notebook-sized poster |

## Kernel-free replay and cold reopen

`wavelab_replay.html` embeds the compact scene and fixed renderer. It needs no
kernel, no Jupyter server and no network fetch.

Public workbench promotion was performed against the existing public preview
root without a broad restart:

- `workbench/WaveLabAnimation.ipynb` — 431,850 bytes.
- `workbench/journals-mu-webgpu-animation-gpu-1212/` — poster, notebook poster,
  replay, scene and 1080p media.
- Cold no-kernel copy: `_p0-cold/cold-WaveLabAnimation.ipynb`.
- Authenticated contents API verified notebook, replay and poster content.
- Cold reopen browser result: **1 static image, 4 artifact links, 0 errors**.
- Actual workbench browser result: **1 static image, 4 artifact links, 0 errors**.
- Public route: `https://jupyter.fpl.dev/lab/tree/workbench/WaveLabAnimation.ipynb`
  (SSO protected; direct public GET redirects to SSO as expected).

Catalogue publication, source push and release publication remain release-owner
work. The live release worker referenced by the P0 receipt is `262ea530…`.
`promotion-candidate.json` records the deployed bytes, SHA-256 values, cold
reopen result and the explicit handoff. No push credential is held by this lane.

## Tests

- New contract tests: **6/6 OK**.
- New Chromium+WebKit browser tests: **4/4 OK**.
- Full integration suite: **133 tests OK, 24 skipped**.
- Logs: `logs/contract-tests.log`, `logs/browser-tests.log`,
  `logs/all-integration-tests.log`, `logs/webkit-mode.json`,
  `logs/cold-reopen.json`, `logs/cold-reopen.log`.
- Cold screenshots: `logs/cold-workbench.png`, `logs/actual-workbench.png`.


## Browser WebGPU qualification (2026-12-12)

Qualification harness: `qualification/qualification.json` and
`qualification/QUALIFICATION.md`. It runs the shipped browser module at a
1920×1080 viewport against both a hardware and a software WebGPU adapter.

| run | actual backend | adapter | class | framebuffer | plot framebuffer | 60 Hz p50/p95 | 30 Hz p50/p95 |
|---|---|---|---|---:|---:|---:|---:|
| hardware | WebGPU | nvidia / ampere | hardware | 1918×995 | 1742×893 | 2.9 / 6.6 ms | 2.6 / 6.1 ms |
| software | WebGPU | google / swiftshader | software | 1918×995 | 1742×893 | 41.3 / 50.1 ms | 37.6 / 43.5 ms |

The hardware run is inside the 60 Hz and 30 Hz budgets. The software adapter is
inside neither budget and is explicitly labeled `software`, not presented as
hardware. WebKit remains an actual Canvas2D fallback because `navigator.gpu` is
absent.

GPU readback correctness was checked against the same analytic color mapping at
49 plot samples:

- hardware: `ok=true`, max channel delta **2**, mean **0.84**
- software: `ok=true`, max channel delta **2**, mean **0.80**
- Soil probe vs browser analytic evaluator: max abs error **1.63e-8** over 25 points

Animated/parameter-change qualification captured actual screenshots and measured
pixel changes:

- wavelength `0.020 → 0.030 m`: **1,524,062 / 2,073,600** pixels changed on hardware
- source separation `0.080 → 0.120 m`: **1,538,943 / 2,073,600** pixels changed
- time `0.00 → 0.75 s`: **1,539,588 / 2,073,600** pixels changed
- time `0.75 → 1.50 s`: **1,538,169 / 2,073,600** pixels changed
- software adapter produced the same order of change; screenshots are preserved
  under `qualification/screenshots/`

Kernel-free saved replay qualification: playback advanced from `0.100 s` to
`0.440 s` with no kernel attached, and 60/30 Hz scrub loops completed on both
adapters. VFS media verification (`qualification.json → media_verification`)
re-fetched the authorized MP4/WebM/GIF by content id, re-hashed the bytes, and
checked dimensions/codecs with `ffprobe`: MP4 H.264 1920×1080 60 fps, WebM VP9
1920×1080 60 fps, GIF 640×360; content ids and SHA-256 values all match the
manifest.


## Live visualization alongside cached results (2026-12-12)

`WaveLabLive.ipynb` adds a live widget beside the cached poster/replay. The
reactive cell returns a compact animation scene; parameter events update declared
Soil definitions and re-execute that pure cell through the existing
`journals-sci-1212` Loam image. No Python evaluator, second image or inline frame
array is used. A failed update keeps the last good scene and marks it stale.

Actual live JupyterLab browser qualification used an isolated loopback
secure-context server (`http://127.0.0.1:8903`) with the same public workbench
root and the installed `soil-wavelab-live` kernel:

- actual mode: **WebGPU**, adapter **nvidia / ampere**, class **hardware**
- live widget framebuffer: **1006×360**; plot **830×258**
- live render timing: **p50 3.9 ms, p95 10.0 ms** over 60 samples
- typed controls: **3**
- wavelength `0.020 → 0.030 m` recomputed live, renderer stayed
  `webgpu:nvidia`, status `ready`
- source separation `0.080 → 0.120 m` recomputed live sources to
  `x=-0.06, +0.06`
- cached-to-live cold no-kernel check: **1 cached image, 6 links, 0 live
  widgets, 0 errors**

Public workbench URLs:

- `https://jupyter.fpl.dev/lab/tree/workbench/WaveLabAnimation.ipynb` — cached
- `https://jupyter.fpl.dev/lab/tree/workbench/WaveLabLive.ipynb` — cached + live

The live hardware test used the secure loopback origin. The public IPv6 preview
origin is not a secure context, so it was not used to claim WebGPU. Catalogue
publication and branch push remain release-owner handoff.

Live VFS evidence:

- live browser receipt:
  `blake3:478c383c27e99269acd61e49bf714b1ac3b1b4d7a9c54639f0a1a8c9a8810ae9`
- executed live notebook:
  `blake3:f90e89fc5ec9384b1ff1bfe0503d46934f024f76c505cbc86cc2d219a89cd15f`
- cold cached result:
  `blake3:e117f99a0bc5b5a703796e4d5fff24ec624489ea54b935ac1f5ff86e16947fe6`
- live before wavelength screenshot:
  `blake3:8ec8763eb99f3bcb37f150e2b4e936956955c407cdeb79b2c1c464e802795a69`
- live after wavelength screenshot:
  `blake3:125ebb487b9bcc95509da4b7224d5178d6fce13864dbd0ea8da16b02ab5b1aac`
- live after separation screenshot:
  `blake3:bd7fc61cdf87716715511c4442ad59b40dcada8cccbfbe81fb957ebb6116d6f3`

## VFS evidence (FPL, `avery@fpl.dev`)

- Manifest: `vfs://fpl/artifacts/journals-mu-webgpu-animation-gpu-1212/VFS-MANIFEST.json`
  (final content id is recorded in `attachments.json`, which hashes the manifest).
- Scene: `blake3:8e31deb8cfa6ed84fa17ed505c4f8076027607eff2d38c44c45861371f3556be`
- Replay: `blake3:96429e334e23a5d93fe6792f89f1a91ecd20b74bfa94c30789081307ffb1194f`
- Poster: `blake3:bd1b36b7c54a2135402575eb27dd3e42b53161973c25d09747cf68534d10eef9`
- Hover poster: `blake3:e3dff40f81cf689f42d02f6010238d2342b6a3125a46746ca54e1e3abd2adda6`
- Notebook poster: `blake3:1abc688fc46b13ab9046611c2227112266402dd8c7c5c0086c3489dd2166569b`
- MP4: `blake3:554e259f7ec2c3a786dd00be56badaddcc5bb85ef8f7a7d50cfb6af9a290f98f`
- WebM: `blake3:ad8cf373cc94321b1856ba445a035770124f83af7f97db90e09a4da21c1b5f0a`
- GIF: `blake3:c030a613b639146d3cba96e01ec816542444f08f7ea4162daa0aa6bf41e35342`
- Executed notebook: `blake3:5cbe78079a37e51d05b0b7d78636b9fb431ba25e3b525c37f936a37fd90469a6`
- Browser matrix: `blake3:cbeb724ab91b0c4af2f0610b08c6d327c7a1154a9a6b220534ed689deb959694`
- Promotion candidate: `blake3:85ee07d5e55a11ea525e7855ed52d04317db7d94638cf2708b047f917f97f535`
- Qualification JSON: `blake3:b835b3f75cfcf0d770117a88292fb02dca89cfb9f7d85386c43b9cc1342fe63a`
- Qualification report: `blake3:64fb3ce4e3a6ce4c34a12b261053d2b1c144590e4a2916c7ab9eeaea7d5a90d7`
- Hardware base screenshot: `blake3:61e31c4cea4c559e6a64cbec695cdbbfe6b709801b81f786a6e5bd31bd777d71`
- Hardware wavelength-0.03 screenshot: `blake3:2e81242011b545291b6dc93fda45344f8e88677818f52be07ec9163075b15b6e`
- Hardware separation-0.12 screenshot: `blake3:80d9c368f2a9272354085b27b0677f43ece2660cd1336bb173dfd3b28b56af2d`

## Honest limits

- Two-source interference is a linear scalar wave model with cylindrical
  spreading; it is not a nonlinear fluid/CFD solve.
- The `waves/angular-frequency` helper bug is bypassed here and remains a
  science-library follow-up.
- The scene is intentionally capped at 8 sources and the shader uses a fixed
  source-array bound; more complex fields need a reviewed contract extension.
- WebKit has no WebGPU in this environment. The fallback is correct and labeled,
  not a hardware claim.
- The public workbench files are deployed and cold-verified, but catalog
  publication and the source push/PR remain release-owner work. No unverified
  production/catalog promotion is claimed.
