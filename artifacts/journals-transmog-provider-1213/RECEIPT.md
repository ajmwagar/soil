# Journals Transmog + Black Book provider bridge — receipt

Date: 2026-12-13  
Task claims: `journals-aerospace-transmog-lab`, `black-book-provider-gap`  
Branch: `feat/journals-transmog-provider-1213`  
Code commit: `8b2d5460b17a0a2a180386ee8fbd4b528b488ed7`  
Final branch HEAD: `2a150e398d07320584ebf475f72c617bf9157468` (build-script target-dir fix)  
Base: `940437c` (latest Journals/WaveLab layout evidence; includes the merged
`journals-transmog@0.1.0` cached reader)

## What was reconciled

The prior audit (`68cd1cb`, Black Book `f5a7c0b`, no provider on agora-one) was
still correct about the *then-installed* set. Re-inspection found no installed
Transmog or Black Book Spore/plugin on this host. It also found that the actual
Transmog source export contains the full kernel/DFM/stack-up APIs and that the
audited `black_book` revision contains the planar FK/IK APIs. The existing
`packages/transmog` package was a cached-output reader only.

This slice therefore adds a **bounded canonical Loam IPC bridge**, not a second
math engine:

```text
Journals Python notebook
  -> loam run engineering <operation>
  -> consumer wasm
  -> fpl:engineering/native@0.1.0
  -> Wasm adapter
  -> loam:plugin/ipc@0.1.0
  -> native sidecar
  -> actual Transmog kernel/DFM/draft + black_book kinematics/ik
```

## Delivered

- `spores/engineering-native` — `fpl.engineering.native` plugin package:
  typed WIT, Wasm adapter, consumer command, native sidecar, build/test scripts,
  local development seal and `spore.lock`.
- `packages/transmog` bumped to `journals-transmog@0.2.0`: cached-output helpers
  retained, plus typed provider request/evidence forms and provider provenance.
  It still contains no CAD, tolerance or robotics algorithm.
- `integrations/jupyter/journals/EngineeringProviderLab.ipynb` — one actual
  provider-backed Python notebook, with Tend pinning to `journals-transmog@0.2.0`
  and the live provider path.
- Shared Mu renderer WGSL fix: `let t` -> `var t` in the mesh fragment shader.
  This was the known bug that made the shared mesh WebGPU pipeline invalid.
- Successor Marbles tasks `soil-wn6a` (Synesthesia provider audit), `soil-9ayg`
  (Panopticon provider audit, depends on `soil-3fff`) and `soil-ieu6`
  (Black Book civil 3D joint-tree expansion). Existing Yggdrasil/UMIE, eval/RL
  and Mycelium tasks were inventoried rather than duplicated.

## Actual numbers

Source: `artifacts/journals-transmog-enclosure-1212/enclosure-coupon.ron`,
provider `fpl.engineering.native` `0.1.0`, actual Transmog source export
`0.1.1-drafting`, black_book `f5a7c0b34635a48f29b70adad205995ca0f54dd2`.

Geometry / DFM:

- volume `34622.364526613404 mm^3`, mass `0.0934803842218562 kg` (Al 6061)
- `880` vertices, `1764` triangles, bbox `60 × 60 × 15 mm`
- DFM `blocked`: `1` blocker, `2` warnings, `1` note, 4 findings
- 5 recovered features; ray wall triangle samples `3.0 .. 60.0 mm`
- mesh content hash `5e91e08dd93c460c`
- design SHA-256 `e7612248ede67aab57b25f19d9a5d7901de1da235a86aeed0e0d1f9a96054e5a`

Dimensional stack-up (ISO 2768-m, ⌀10.770 hole / ⌀10.160 pin, 82.55 mm pitch):

- nominal clearance `0.610 mm`
- worst clearance `0.210 mm`, pitch mismatch `0.600 mm`
- margin `-0.390 mm`, `assembles=false`

Black Book planar 2R FK/IK (link lengths `1000/600 mm`):

- FK q `(0.7, -1.1)` -> `(1317.4787836862197, 410.5666818525008, 0) mm`
- IK from zero guess converged in `4` iterations
- position error `7.670661432009928e-07 mm`, orientation error
  `2.3077678656946432e-10 rad`

Browser:

- Chromium headless, WebGPU, NVIDIA Ampere, hardware adapter
- 1764 triangles, 5 markers, orbit yaw `0.72 -> 1.92`, zoom `1 -> 1.12`
- screenshot `browser-evidence.png`, raw evidence `browser-evidence.json`

## Verification run

- sidecar contract: `engineering sidecar ok: geometry, DFM, stack-up, FK, IK`
- notebook execution: 8 code cells, 0 error outputs
- provider verification: all five checks true
- `packages/transmog` contract: `true`
- `tend lock --check` / `tend context --check`: OK
- static Journals verify: `OK 26 journals, 25 inventory notebooks, 11 landing files`
- existing Mu mesh tests: 7 OK; mesh browser test: 1 OK after the WGSL fix


## VFS evidence

Root: `vfs://fpl/artifacts/journals-transmog-provider-1213/`  
Manifest: `artifacts/journals-transmog-provider-1213/VFS-MANIFEST.json`

Key content ids:

- executed notebook `blake3:ad5516fab2f7066191778a97b7718045c870d7004aa6acc9a77160de6ddd682c`
- browser screenshot `blake3:1e4331f036693f2cc594e85396f849db35e4bb7dcf95c833fcdb26a70735be72`
- provider verification `blake3:f1dde332b2f6274a49b162dfc73690f6536a812572827fb65e52e078d01557a4`

The manifest lists every published file and excludes itself to avoid a
self-referential digest.

## Deployment

- Executed notebook: `https://jupyter.fpl.dev/lab/tree/workbench/EngineeringProviderLab.ipynb`
- Preview root: `/home/ajmwagar/swiss-watch/jupyter-preview/root`
- Isolated provider roots:
  `/home/ajmwagar/work/journals-transmog-provider-1213/.scratch/engineering-provider/{commands,spores}`
- No global Spore/command root, no Jupyter restart, no user notebook/data
  overwrite.
- No push, PR or merge was performed by this lane. Release owner must integrate
  the branch and resolve normal merge order.

## Blockers / honest gaps

- The provider is installed only in isolated qualification roots; it is not
  promoted to the user's global Loam roots.
- The Transmog source export has no `.git` metadata. Provenance is the source
  export path plus `Cargo.lock`/crate hashes and version `0.1.1-drafting`, not a
  commit claim.
- No FEA, CFD, CAM toolpath, volume meshing or manufacturing release is claimed.
- The bridge is single-body for geometry/DFM; multi-body documents are refused
  rather than partially analysed.
- Live `verify.py --root` reports pre-existing deployed-hash drift on unrelated
  notebooks (`Showcase`, `LiveImage`, `ChaosLab`, `LorenzTrails`, `WaveLab`,
  `WaveLabAnimation`, `WaveLabLive`, `ProjectAnalytics`, `EngineeringLab`).
  Those files were not modified by this lane. `EngineeringProviderLab` passes.
- Civil use only: no weapon optimization, targeting or terminal-effects path.
