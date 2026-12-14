# P0 Journals persistent Mu/GPU output — 2026-12-12

Marbles: `journals-persistent-mu-output-p0`  
Branch: `feat/journals-persistent-mu-output-p0`  
P0 code: `437386b`; GPU-scene persistence: `8b68c92`; GPU merge: `a2fcfc4`  
Coordinated pins: science f0c49d8 via `53155d9`; GPU animation `c043d18` / evidence `865d80b`  
Base release: `bc9883e`; lanes: release `262ea530…`, science `3114c95f…`, GPU `4dcb50ac…`  
Status: **actual workbench delivery verified; local commits only, not pushed.**

## Actual public workbench URLs

- https://jupyter.fpl.dev/lab/tree/workbench/WaveLab.ipynb
- https://jupyter.fpl.dev/lab/tree/workbench/ChaosLab.ipynb
- https://jupyter.fpl.dev/lab/tree/workbench/ProjectAnalytics.ipynb
- https://jupyter.fpl.dev/lab/tree/workbench/WaveLabAnimation.ipynb

These are the real files in
`/home/ajmwagar/swiss-watch/jupyter-preview/root/workbench/`, not isolated copies.
Existing files were backed up before atomic replacement. No broad Jupyter
restart, shared-image reset, or user-session reset was performed.

Actual deployed hashes:

| notebook | sha256 |
|---|---|
| WaveLab | `e2418e507b2b31ff8c9d86b94281f5bcc9844cce359d410d560f468f21570430` |
| ChaosLab | `ba1107332ed4a8288b5b5fc9d4fdba22ac1de4639bd01c36af52d4ee8d2736d5` |
| ProjectAnalytics | `0e97f9af161a7e75c74a0642f0f523634c1457689050caf2d7d451fed6a2722e` |
| WaveLabAnimation | `ab722cf64626b7cc52ec540f2b40cb65a2dcda7d4fc5428ffb3ae6d3223bc5a6` |

## Exact diagnosis

1. The old saved Mu outputs had widget-view + `application/json` + text, but no
   static SVG/PNG fallback and no saved widget state/LayoutModel. JupyterLab
   preferred the widget or JSON tree, so a disconnected reopen showed no plot.
2. Saved anywidget state, when present, referenced a LayoutModel that was not
   saved. The P0 materializer now saves both model and LayoutModel.
3. Old gallery/scientific kernels logged
   `[IPKernelApp] WARNING | Unknown message type: 'comm_open'` and `'comm_msg'`.
   The new `soil-mu-p0-1212` kernels start/attach idle without those warnings in
   the recent startup/attach log. A residual debugger
   `debug_request NotImplementedError` is non-fatal and unrelated to rendering.
4. ProjectAnalytics had never been deployed; it is now cataloged, executed and
   live. The GPU-analytic WaveLabAnimation notebook had a poster/replay but no
   typed scene embedded in the saved notebook output; P0 now embeds the compact
   `soil.field.scalar.animation.v1` scene beside the saved poster.

## Persistence contract

Every Mu plot now saves:
- typed `application/vnd.mu.present.v1+json` (`soil.mu.plot.v1`);
- deterministic `image/svg+xml`;
- deterministic `image/png`;
- `text/plain`;
- live `application/vnd.jupyter.widget-view+json`;
- saved widget + LayoutModel state.

WaveLabAnimation saves its poster PNG and the typed analytic GPU scene as
`application/vnd.mu.scene.v1+json` plus metadata, while the VFS scene, standalone
replay HTML and 1080p media remain authoritative. No second evaluator or
interactive renderer was added. Failed reactive updates keep the last-good spec
and display explicit stale status. Mutating cells are still never replayed.

## Verified actual behavior

Live authenticated workbench, kernel attached:

| notebook | Mu cards | controls | errors | interaction proof |
|---|---:|---:|---:|---|
| WaveLab | 3 | 3 | 0 | wavelength 0.02→0.03 changed field fill |
| ChaosLab | 2 | 3 | 0 | rho 28→35 final separation `21.41134543117444` |
| ProjectAnalytics | 2 | 1 | 0 | KPI/status/trend view rendered |
| WaveLabAnimation | poster + replay links | — | 0 | saved GPU poster and standalone replay |

Actual deployed bytes, cold reopen with no kernel:

| notebook | saved visuals | errors |
|---|---|---|
| WaveLab | 3 PNGs | 0 |
| ChaosLab | 2 PNGs | 0 |
| ProjectAnalytics | 2 PNGs | 0 |
| WaveLabAnimation | poster PNG + 4 artifact links | 0 |

The GPU scene is 2 KB of compact analytic parameters, not per-frame arrays. The
recorded Chromium run used an NVIDIA/ampere WebGPU adapter; WebKit fell back
honestly to Canvas2D. The saved mode/reason and measured timings are in the GPU
evidence. Production promotion/push remains release-owner work.

## Tests and receipts

- `integrations/jupyter/journals/ci.sh`: **143 tests OK, 25 skipped**; static
  verify **OK 21 journals, 20 inventory notebooks, 11 landing files**.
- `verify_persistence.py --root …`: **OK 8 typed Mu/scene outputs across 4
  deployed notebooks**.
- Tend context check OK; numerics and waves contracts both `true`.
- GPU animation tests: contract + browser tests OK; existing integration suite OK.

Logs: `journals-ci-final.log`, `verify-persistence-final.log`,
`tend-context-check.log`, `kernel-start-attach-recent.log`, GPU worker evidence
`vfs://fpl/artifacts/journals-mu-webgpu-animation-gpu-1212/VFS-MANIFEST.json`
(`blake3:5a0d21f1ca517a001a3b791d6b60dafb49b218f735d3b92175313ff43d7a5efb`).

## VFS evidence

Prefix: `artifacts/transcripts/journals-p0-persistent-output-1212/`

| attachment | content id |
|---|---|
| actual-WaveLab.png | `blake3:33ac49a724b9a082bbeee9a478b1b3ede7f134ef64c7db83a089fd8d511faba9` |
| actual-ChaosLab.png | `blake3:f04eabdb55adb7c27658ca4f987de58666d9a5016cfc035c15a07d83e54a1b2e` |
| actual-ProjectAnalytics.png | `blake3:d62c7c750ad890e859a89b1a12c1abd966616321d51575869053a3d6e12ebdfc` |
| cold-actual-WaveLab.png | `blake3:88cf8416b1fd0c91ac6e65278ea0ba50d9a377b9770b3e92127a22bf48de5bc6` |
| cold-actual-ChaosLab.png | `blake3:9ea006f6246168f2e89cb15149361d31a8d25c7ac25f844feac890b5f3a0437d` |
| cold-actual-ProjectAnalytics.png | `blake3:fc7afff5e677e41fc258bfe204f82a10936dc09775657d5f10b0354e38a239dc` |
| gpu-actual-WaveLabAnimation.png | `blake3:879711f837f7d36c57334bf61143f323abed6a446ab3cd9dcef8f2f2cae93c0d` |
| gpu-cold-WaveLabAnimation.png | `blake3:7082e3977ef6bcb70fd7b55dced787887973efb2d1bd5b910a39491ff47e9a00` |

## Remaining blockers / honest limits

- No push credential/PR. All commits are local; release worker `262ea530…`
  must publish/integrate.
- The `soil-mu-p0-1212` kernelspec and `/tmp/loam-p0-1212` image root are
  host-local preview infrastructure, not immutable production deployment.
- `verify.py --root` still reports pre-existing unrelated deployed hash drift for
  `Showcase` and `LiveImage`; the catalog source gate and P0 persistence verifier
  pass.
- Cold reopen without a kernel shows saved static visuals; interactive
  pan/zoom/hover requires the canonical widget manager/kernel. This is explicit,
  not hidden.
