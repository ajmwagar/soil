# ChaosLabLive — live WebGPU twin Lorenz workbench

Date: 2026-12-12 (Agora One lane `journals-chaoslab-live-1212`)  
Marbles: `soil-4q2e` under epic `journals-scientific-showcase`.  
Branch: `feat/journals-chaoslab-live-1212`  
Code commit: `61963f2`  
Base/integrated branch inspected: `d61f88c` (`feat/journals-wavelab-p0-interaction-1212`), which already contains WaveLab live commits `74a275c`/`82b5e10`, persistence commits `6121a1d`/`73fc161`, scientific-showcase pin `f0c49d8`, and the ChaosLab 3D scene commits `206b2bd`/`20fa6a9`.  
Worktree: `/home/ajmwagar/work/journals-wavelab-p0-interaction-1212`  
No broad Jupyter restart, no shared-image reset, no second renderer stack, no mutation of existing user notebooks.

## Delivered

- **`workbench/ChaosLabLive.ipynb`** (sha256 `b819138325626d430756a13ea31301de54a76a92354d0d9a47088c8adfb8d283`), a versioned public workbench notebook alongside the existing `ChaosLab.ipynb`/`LorenzTrails.ipynb`.
- Pure Soil declarations for **σ, ρ, β and initial perturbation ε**, executed through the existing `numerics/lorenz-live` + generic `mu/trajectory3d` contract and the existing Loam typed image.
- Renderer `0.2.0`: separate **GPU line and point buffers** for both trails with distinct colors, orbit/pan/zoom, pause/play/scrub, optional **trail length** (10–100%), and actual **z(t)** and **log₁₀ separation** plots from the same compact scene buffers.
- Saved last-good **typed scene + SVG/PNG/text** output; the notebook has no widget-view dependency, so a cold reopen shows the static plot. A cached poster, standalone replay and short MP4/WebM remain playable without a kernel.
- Safe pure-cell restore: rerunning the two code cells re-executes only the pure experiment source with declared definitions; failed or mutating cells are not replayed. Explicit attach stays on the isolated `soil-mu-3d-1212` kernel / `lorenz-3d-1212` image.
- Bounded scene contract: max 8 trails, 4096 points/trail, framebuffer cap 4096, DPR cap 2; scene buffers reject non-finite/misaligned data and scenes cannot supply WGSL, URLs or executable code.
- Added β to the declarative Lorenz parameter schema and verified the numerical probe against actual Soil RK4 states.

## Actual live browser qualification

Source: `artifacts/chaoslab-live-1212/live-browser.json`.

- Authenticated JupyterLab preview, fresh workspace and fresh `soil-mu-3d-1212` kernel session. Public URL: `https://jupyter.fpl.dev/lab/tree/workbench/ChaosLabLive.ipynb`.
- Browser: Chromium `159.0.8154.6`; actual **WebGPU**, NVIDIA **ampere**, `isFallbackAdapter=false`, `software=false`, class `hardware`.
- Cold state before Run All: 1 cached poster image, 6 links, **0 live widgets**, 0 errors.
- Run All: 1 live trajectory widget, **0 cell errors**, 0 console/page errors.
- Initial scene: 2 trails × 351 points, duration 17.5 s, final separation `0.20265650531971388`.
- Local interaction: trail length `100 → 40%`; charts present; orbit/zoom/play/scrub covered by the browser tests.
- Live Loam recomputes through the kernel (not Python math):
  - ρ `28 → 35`: separation `0.202656505 → 4.302199811`
  - β `8/3 → 3.5`: separation `4.302199811 → 28.982284799`
  - ε `0.001 → 0.005`: separation `28.982284799 → 23.076476422`
  - σ `10 → 12`: separation `23.076476422 → 9.791353642`
- 60-frame timing sample on the actual live scene: render p50 **3.4 ms**, p95 **4.4 ms**, max 4.8 ms; frame interval p50 **16.6 ms**, p95 **18.2 ms**, within the 16.67 ms budget. Report actual values, not a nominal FPS claim.
- Screenshots: `chaoslab-live-browser.png` (full authenticated page), `chaoslab-live-widget.png` (full-size widget), `chaoslab-live-cold.png` (static cached reopen with no live widget), `chaoslab-live-replay.png` (standalone replay).

## Cached replay and media

- Standalone replay: `workbench/chaoslab-live-1212/lorenz_trajectory_replay.html`; actual Chromium WebGPU, NVIDIA ampere, 702 points, **no console/page errors**, no kernel/Jupyter/network required.
- Media rendered from the same typed scene through the existing host `ffmpeg`: 8.03 s H.264 MP4 `142825 B`, VP9 WebM `151121 B`, poster `92380 B`; 1920×1080 at 30 fps.
- Poster time is bounded inside the looping timebase so the saved poster shows the full trails rather than an empty endpoint.
- `artifacts/chaoslab-live-1212/media-receipt.json` records the browser/GPU and media probe data.

## Tests and Tend/numerical verification

- Targeted suite: **26 OK** across trajectory contract, actual Chromium/WebKit browser, Loam/warm-browser bridge, declarative Lorenz, mesh and mesh-browser regressions (`logs/tests-targeted.log`).
- `verify.py`: **OK 25 journals, 24 inventory notebooks, 11 landing files** (`logs/verify.log`).
- The live kernel verifies the structured `tend.context.v1` loader receipt and a separate `(mu/version)/(journals-runtime:version)` probe before executing. The repository Tend tool was used through the existing WASM runtime to regenerate `tend.lock.json`/`tend.context.soil` after the numerics change; the live kernel accepted the new context.
- Numerical reference tests cover the known oscillator, RK4 convergence, Lorenz reference state, determinism and initial-condition separation; the scene probe max absolute buffer error in browser evidence was `9.351970859938774e-07`.

## Coordination and release owner

- The branch is local only; this lane holds no push credential and opened no PR. The release owner must merge `feat/journals-chaoslab-live-1212` (base `d61f88c`), merge the catalog/README entry without overwriting existing workbench notebooks, and decide stable promotion.
- Cross-lane release coordination remains with the existing `mycelium-program-kqhd` release coordination referenced by the WaveLab/Lorenz handoff. No stable production promotion is claimed here.
- The existing `journals-chaoslab-3d-webgpu-1212` task remains the historical scene lane; this work is a new child of `journals-scientific-showcase` (`soil-4q2e`).

## VFS evidence (authorized Desktop `fpl`, principal `avery@fpl.dev`)

Manifest: `vfs://fpl/artifacts/journals-chaoslab-live-1212/VFS-MANIFEST.json`  
Manifest content id: `blake3:2324042c7fbc6ea42f678e5ef2c2ac2ca17e75f819e28be09bb2f9e68448ba03`  
Attachments: `vfs://fpl/artifacts/journals-chaoslab-live-1212/attachments.json`  
Attachments content id: `blake3:db21213858f42c3b68b5ee6bc78d44d59a99a67cfe3f79949d7989c707213502`

Transcript prefix `vfs://fpl/artifacts/transcripts/journals-chaoslab-live-1212/`:

| Artifact | Content id | Bytes |
|---|---|---:|
| `chaoslab-live-browser.png` | `blake3:6b793028dbc0fc19cd8d78228c72d332113641d47c8751ee2329c5a4998baef5` | 421884 |
| `chaoslab-live-widget.png` | `blake3:9a9e8281cbe8defc6a9fb7a9c2510941a95d5baf6a72196d0b1be47734761295` | 65531 |
| `chaoslab-live-cold.png` | `blake3:648d03a48f290cd394753a7567e5a1e99b889da624f64ad808b4811eee6e91ef` | 434556 |
| `chaoslab-live-replay.png` | `blake3:2acee41c0df8ae53d60e6a9979c99e5087f84cb02ea1b0a14a0d72c94cc7b2bf` | 94120 |
| `chaoslab-live-poster.png` | `blake3:5c27c5d8d0d8fe05a17dfb1ee50f5f319d39bc02747cf1dda6abcf86c9bc49e8` | 92380 |
| `lorenz_trajectory_replay.html` | `blake3:370155e2ec35adaa2a310bef12c60deb871514ade9ebe1ca43a5a6f87419d13d` | 107698 |

The manifest also records the executed notebook source (`blake3:0656cc644a8ae9d0a27ed955d54f3def1a73c56cc83523787820cb7425bc6f01`), renderer/kernel/numerics sources, media receipt, cold/live/replay JSON and test logs.

## Honest limits

- Public preview workbench, not a production promotion. WebGPU was qualified on a secure loopback origin (`127.0.0.1` proxy to the IPv6 preview server); the public IPv6 origin itself is not a secure context, so WebGPU must be re-qualified after any TLS/origin change.
- WebKit on this host has no `navigator.gpu`; its actual result is WebGL2/Canvas2D. No Safari WebGPU claim is made.
- The final separation is a measured trajectory separation, not a fitted Lyapunov exponent; Lorenz-63 is not a forecast.
- The Black Book provider gap remains open. This notebook uses the qualified Soil numerics library rather than inventing a native provider.
- No eval/RL crate backport, BLE, secret, paid compute, duplicate runtime or broad restart is included.
- The notebook's saved static output is canonical for cold reopen; re-running the experiment cell with the named kernel restores the interactive widget.
