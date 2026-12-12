# Continuation qualification — LorenzTrails live fix + WaveLab sustained latency

Date: 2026-12-12 (Agora One lane `journals-lorenz-p0-fix-1212`)  
Branch: `feat/journals-wavelab-p0-interaction-1212`  
HEAD: `de1b861eada2828b8dc19ca1b5c53ac4622daf53`  
Base: `82b5e103c291eb8d8ac5d8a1bc4815dcd3790bc4` (`82b5e10`)  
Upstream status: **local branch only; nothing pushed, no PR. Release-owner merge required.**

## Exact live LorenzTrails re-qualification

Deleted only the scoped test session, then opened the exact deployed notebook in a
fresh authenticated kernel session on the real preview server.

- URL: https://jupyter.fpl.dev/lab/tree/workbench/LorenzTrails.ipynb
- Notebook SHA-256: `8b2113e5d0d2021a27a00415cbe76a78d4d9ef09ab322a52c192a0f837290909`
- Kernel: `soil-mu-3d-1212`
- Run All: **1 trajectory widget, 0 cell errors, 0 console errors**
- Actual mode: **WebGPU**, NVIDIA `ampere`
- Parameter changes:
  - rho `28 → 35`: final separation `0.20265554651861437 → 4.302199011843561`
  - then sigma `10 → 12`: final separation `4.302199011843561 → 15.813218982634577`
  - controls remained present and the scene updated in place each time
- Screenshot: `lorenz/lorenz-final-live-rho35-sigma12.png`
- Raw results: `lorenz/live-param-results.json`

No Python cell executed; no founder image/session was reset; no broad restart.

## WaveLab sustained interaction check

Same fixed declarative WaveLab notebook, isolated authenticated kernel, actual
Chromium WebGPU NVIDIA ampere. Sustained mouse drag was 200 steps (~6-7 s), not a
short synthetic tap.

| Measurement | Result |
|---|---:|
| drag duration | 7236 ms |
| local input→paint p50 | 16.5 ms |
| local input→paint **p95** | **18.2 ms** |
| local input→paint p99 | 24.7 ms |
| frame interval p95 / p99 | 16.8 / 16.8 ms |
| DOM rebuilds | **0** |
| authoritative remote requests | **1** |
| remote latency p50 | 99.09999990463257 ms |
| long tasks during drag | **0** |
| long tasks after release | **0** |

Sustained 10 s playback: frame interval p95 `16.7 ms`, p99 `16.8 ms`; renderer timing p95 `1.1 ms`. The 300 ms release/debounce now prevents slow sustained drags from enqueueing per-tick Loam requests.

## VFS retrieval verification

Retrieved with `fungos-vfs get` and checked with `b3sum`:

- Lorenz receipt: `blake3:a50da63aedc3ee9fdafc2b70ba3fb5d2f36d02024f4eb8f1b22e68940527d375`
- Lorenz manifest: `blake3:6d29de1b320f9a287f1cacbe07bdcbf05e213794a06bd310af44213d828a7532`
- Lorenz attachments: `blake3:ddbc7844d286724ddd6ca49ee766446c3c7b0f9710feed371c2ba63ee6630dc5`
- Lorenz live screenshot: `blake3:7c872a5c3eec4686d93ff3b70ec56e5fee8bf01e51cfba1a15fd2747d5af9e50`
- WaveLab declarative receipt: `blake3:3d456da5aa89327e69df05b08cab2dd111d7deff951dd874ab44a4fb68d289e9`
- WaveLab manifest: `blake3:12b35b387dbdb9f9f39a605e845b5cdb47e8683d4c9e938172ea985b4ee38527`
- WaveLab attachments: `blake3:ad4f55ea1c32db40a5a128ac416d757424db6149c538ac3aa2180df70406261a`
- WaveLab screenshots: before `blake3:6cd5fae093f904ffa744f601bb6d25e693774973295e5821275c36b71c00f2b4`, after `blake3:01b0725c967414751c37094068a07dc1437156f5865106893f0af4ab4084ca8b`

All retrieved hashes match the published manifest entries.

## Merge handoff to release owner

- Patch: `blake3:806884e0c0204034518aab85d6df661ed9cc240abc9a56d4bd5dde390115e60c`
- Bundle: `blake3:a16e9f05eaba7b79086741c8efad15fb9b2c7f47178c8548c6fdcbb560ca017c`
- Exact commits: `a3cc5be`, `0c29e5d`, `0296c8f`, `bfe211b`, `d244f19`, `41809b7`, `de1b861`
- Merge target/coordination: `mycelium-program-kqhd` cross-lane release coordination
- No push credential is held by this lane. The release owner must merge the branch
  and may use the patch or bundle. Do not reset founder images/sessions.

## Continuation VFS manifest

- Manifest: `blake3:57b8e66a482b28145a57c224ae7872fb85e3f707b9c9f9c089d8627332e99186`
- Attachments: `blake3:81f7f477e5f8c3c2ffc06b7158e4c04a4f142e16d97082cdcb81171ba0503cd5`
- Prefix: `vfs://fpl/artifacts/journals/lorenz-p0-fix-1212/continuation/`

| Artifact | Content id | Role |
|---|---|---|
| `continue-summary.json` | `blake3:5f11d07c3e90d83105dbd94719cdbe65045b43ba94a2dc295772fc93058f50e4` | exact qualification + upstream status |
| `handoff/lorenz-wavelab-p0-fixes.patch` | `blake3:806884e0c0204034518aab85d6df661ed9cc240abc9a56d4bd5dde390115e60c` | release-owner patch 82b5e10..HEAD |
| `handoff/lorenz-wavelab-p0-fixes.bundle` | `blake3:a16e9f05eaba7b79086741c8efad15fb9b2c7f47178c8548c6fdcbb560ca017c` | release-owner incremental git bundle |
| `handoff/diffstat.txt` | `blake3:2127088c7eeb5d818cd1698c10c64b1b3920dce9b37de1475e729771d8759c75` | merge diffstat |
| `lorenz/live-param-results.json` | `blake3:8f9c3f99f0ba8d622c40c6eff9e84f0b54cf4bf4025e5eb4120bf82c45d4bc50` | fresh-kernel live rho/sigma results |
| `lorenz/lorenz-final-live-rho35-sigma12.png` | `blake3:f9ed75132e2d21c2f1a6475604ce0d4d875a3a38845b3541df24d537e0edb788` | actual live rho35+sigma12 screenshot |
| `wavelab/sustained-drag-metrics.json` | `blake3:edfb273431b74fd1692fa03128cff82185a6084b23af064aef947e900ae3c80c` | sustained drag metrics |
| `wavelab/playback-10s-metrics.json` | `blake3:84f75a4a48ad75b0ff88abb76b66a55b41d5b1c0f4e2a9067d0e75e9487f6db5` | 10s playback metrics |
| `wavelab/playback.png` | `blake3:e16537144cb88ba7a718dea8ad1b52c8a27cdac711eb80e5b7a3f2dc8a17ae10` | playback screenshot |
