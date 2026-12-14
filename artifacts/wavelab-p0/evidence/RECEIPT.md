# WaveLab P0 shared Mu interaction fix — local-first, stale-safe controls

Date: 2026-12-12 (Agora One lane `journals-wavelab-p0-interaction-1212`)  
Marbles: `journals-wavelab-p0-interaction-1212` under feature `journals-mu-webgpu-animation`  
Branch: `feat/journals-wavelab-p0-interaction-1212`  
Isolated worktree: `/home/ajmwagar/work/journals-wavelab-p0-interaction-1212`  
Base: `82b5e10` (`journals-mu-webgpu-animation`)  
Code commit: `a3cc5be`  
No broad Jupyter restart, no shared-kernel/library mutation, no user notebook/session reset, no notebook-specific simulation, no duplicate runtime.

## Defect and shared fix

The deployed WaveLabLive path sent every slider `input` tick through the anywidget Comm to the kernel. The reactive kernel executed Loam synchronously for each queued event, and each scene response rebuilt the widget DOM. A drag could therefore lose its control node, queue stale computations, and replay old scene responses; animation rendering also awaited GPU completion on every frame.

Fixed in the shared Mu/WaveLab runtime:

1. **Local analytic preview**: wavelength/source-separation/wave-speed map directly to the existing fixed WGSL analytic model and update on the next rAF. The animation clock and local preview are independent of remote compute.
2. **Release/debounce commit**: at most one authoritative parameter commit is sent per drag (180 ms idle debounce or `change`), not one per slider tick.
3. **rAF coalescing / latest wins**: local renders are coalesced into one rAF; hover overlay is also rAF-coalesced.
4. **Incremental renderer**: an authoritative scene calls `replaceScene()` in place. The canvas, WebGPU device, pipelines, textures and control DOM are not rebuilt. Local changes made after a request stay visible until their own commit arrives.
5. **Stale-response protection**: requests carry a monotonic `request_id`; the kernel records `reactive_request_id`/`reactive_timing`, ignores `phase=input` previews, and the renderer ignores responses older than the latest sent/applied request.
6. **Non-blocking WebGPU frames**: normal frames submit and return; only readback awaits GPU completion. Chrome updates are throttled, and Canvas fallback uses one tiny ImageData + scaled `drawImage` instead of tens of thousands of per-cell `fillRect` style changes.
7. **Last-good behavior**: failed scene updates/stale responses leave the previous scene visible and mark status stale/recomputing; pause/resume keeps the animation clock separate from remote compute.

## Actual before/after qualification

Surface: authenticated local JupyterLab preview. **Before** used the actual deployed `workbench/WaveLabLive.ipynb` and existing shared `soil-wavelab-live` kernel through an isolated browser proxy. **After** used an isolated authenticated JupyterLab instance and kernelspec `soil-wavelab-p0` pointing at the fixed worktree. No shared kernel was restarted.

Hardware/browser: Chromium `159.0.8154.6`, actual WebGPU adapter `nvidia`/`ampere`, hardware class. WebKit/Playwright `webkit-2388` was exercised separately; it has no `navigator.gpu`, so it selected the labeled Canvas2D fallback.

| Measurement | Before deployed old | After fixed WebGPU | After fixed WebKit/Canvas |
|---|---:|---:|---:|
| slider input events captured | 5 | 31 | 31 |
| DOM/root rebuilds during drag | 2 | **0** | **0** |
| authoritative remote requests | per-tick (old Comm path) | **1** | **1** |
| local input-to-paint p95 | 17.0 ms (few surviving ticks) | **17.8 ms** | **30 ms** |
| local input-to-paint p99 | 17 ms | **17.9 ms** | **38 ms** |
| frame interval p95 / p99 | 16.7 / 16.8 ms (max 100.1) | **16.7 / 16.8 ms** (max 33.4) | **17 / 19 ms** (max 58) |
| long tasks during drag | 0 recorded (control node was replaced) | **0** | **0** |
| long tasks after release | 0 recorded | **0** | **0** |
| remote compute/transport latency | old per-tick queue | **378.9 ms** (one request) | **400 ms** (one request) |

The fixed path keeps 31 local preview paints at 60 fps while the one authoritative Loam recompute completes independently in ~0.38–0.40 s. The old path's control node was destroyed/recreated twice and only 5 input events survived the drag. Before/after recordings are published below.

## Tests

- Targeted final suite (interaction + existing WaveLab contract/browser + Mu reactive): **22 tests OK, 1 skipped**.
- Full `integrations/jupyter/tests` discovery: **140 tests OK, 25 skipped**.
- `integrations/jupyter/journals/verify.py`: **OK 21 journals, 20 inventory notebooks, 11 landing files**.
- New tests cover: rapid local input coalescing and p95 <50 ms; one commit on release; in-place scene replacement with identical root/canvas; stale-request rejection; pause/resume and local change while paused; failed update retaining last-good then valid reconnect applying; WebKit/Canvas fallback.
- Logs: `logs/tests-final.log`, `logs/tests-all.log`, `logs/verify-static.log`, `logs/interaction-tests.log`.

## VFS evidence (authorized Desktop `fpl`, principal `avery@fpl.dev`)

Manifest: `vfs://fpl/artifacts/journals/wavelab-p0-interaction-1212/VFS-MANIFEST.json`  
Manifest content id: `blake3:4557fb19c3a8fd1bdaae5507500852e90a91bd3dfd8efe91bc5cc33ccac642ff`  
Attachments: `vfs://fpl/artifacts/journals/wavelab-p0-interaction-1212/attachments.json`  
Attachments content id: `blake3:0edb837cc6e7f896c1ebb4cc4c83c7b9eaa9448f0b8e230dd3f5859bcf7cbb61`  
Notebook: `https://jupyter.fpl.dev/lab/tree/workbench/WaveLabLive.ipynb`

| Artifact | Content id | Role |
|---|---|---|
| `evidence/live-browser.json` | `None` | combined browser evidence |
| `evidence/before-metrics.json` | `None` | deployed before metrics |
| `evidence/after-webgpu-metrics.json` | `None` | isolated after WebGPU metrics |
| `evidence/after-webkit-metrics.json` | `None` | isolated after WebKit fallback metrics |
| `evidence/before-drag.png` | `None` | actual before screenshot |
| `evidence/after-drag.png` | `None` | actual after screenshot |
| `evidence/comparison-frame.png` | `None` | side-by-side frame |
| `evidence/before-interaction.mp4` | `None` | before screen recording |
| `evidence/after-interaction.mp4` | `None` | after screen recording |
| `evidence/before-after-interaction.mp4` | `None` | side-by-side recording |
| `evidence/before-after-interaction.gif` | `None` | compact comparison GIF |
| `evidence/source/mu_wavelab_animation.js` | `None` | shared renderer source |
| `evidence/source/mu_gallery_kernel.py` | `None` | shared reactive kernel source |
| `evidence/source/test_mu_wavelab_interaction_browser.py` | `None` | interaction regression tests |
| `evidence/source/measure-wavelab-interaction.py` | `None` | measurement harness |
| `evidence/logs/tests-all.log` | `None` | full suite |
| `evidence/logs/tests-final.log` | `None` | targeted final suite |
| `evidence/logs/verify-static.log` | `None` | static verify |

Transcript prefix `vfs://fpl/artifacts/transcripts/journals-wavelab-p0-interaction-1212/`:

| Attachment | Content id |
|---|---|
| `before-drag.png` | `blake3:546b08cc9ced66ce71e7ea0a2308fb2983c995b94ea9a7d8be0e19a82b424ab0` |
| `after-drag.png` | `blake3:d0d027f1eca70be2455f3e347a3fd60cc6807aac82f9e03c8ba0d2650174877b` |
| `comparison-frame.png` | `blake3:a0e820cb7c8e64d7b84e3d0e4f0aed46fe649c7458ab138e738beaf822c3f5cc` |
| `before-interaction.mp4` | `blake3:b73de3fe220e232d7a98566d70ab1ee92c885e1672385e6925844558c2bbe1d9` |
| `after-interaction.mp4` | `blake3:87484165405a82725a3e01ac2a22073c7ce4f7104d4c3dcefd7a9f3adcd6ef9f` |
| `before-after-interaction.mp4` | `blake3:e5126783ca4499782e2f050b9b7961a9364015483dfd7f131138af886db0b7fa` |
| `before-after-interaction.gif` | `blake3:b4dc886bf2f9d39ba79eb662e499fd4306bed4206beb9ba24306ab0f2d4a3287` |
| `before-metrics.json` | `blake3:09c8f73406fde7ed4f8c1628771e1a4b32cfb44f6506bce3835a6a7a04b94af2` |
| `after-webgpu-metrics.json` | `blake3:0fddf66698859c45820ca9ac4a3a178832e5644e67744ab79b637d4ecb6a5a9c` |
| `after-webkit-metrics.json` | `blake3:aeb2c97734eabebc047312556525c7a76bda45937ec1601fe70ef48bc0b10ca3` |

## Coordination and limits

- The shared fix is on `feat/journals-wavelab-p0-interaction-1212` based on `82b5e10`; release owner must merge/publish. The deployed shared `soil-wavelab-live` kernel was **not** restarted in this lane.
- ChaosLab work is isolated on `feat/journals-chaoslab-3d-webgpu-1212`; it should merge/rebase after this shared renderer/kernel fix. It is not conflated with this P0.
- No production promotion, broad restart, user-state reset, secret, paid compute, duplicate runtime or notebook-specific JS simulation is claimed.
- The fixed local path only updates controls that map directly to the analytic WGSL model; generic/sampled scenes still use authoritative recompute and the same last-good/stale semantics.
- The separate founder eval/RL crate backport remains `journals-eval-rl-crate-backport`; it is not part of this interaction lane.
