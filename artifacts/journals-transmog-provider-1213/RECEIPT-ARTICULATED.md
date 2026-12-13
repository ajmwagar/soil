# RoboticsLab articulated 2R — native provider qualification

Date: 2026-12-13  
Branch: `feat/journals-transmog-provider-1213`  
Scope distinction:

- **Loam IPC**: `engineering articulation` → `fpl:engineering/native@0.1.0` →
  native sidecar → actual `black_book` FK.
- **Deployed notebook**: `workbench/RoboticsLab.ipynb` (Python kernel, live
  ipywidgets controls, executed outputs).
- **Standalone browser test**: `scripts/browser_check_robotics_provider.py`
  (Chromium/WebGPU, full-bleed square captures). This is not the notebook and
  not the IPC call; it renders the provider-produced scene.

## Provider

```text
provider_id      fpl.engineering.native
provider_version 0.1.0
interface        fpl:engineering/native@0.1.0
kind             native-sidecar
lock_digest      1ad6adc7301c4f8b27eb05d3cb9b90a530e78182ba070d24bbd7a128019b9d74
signed           true
dev              false
```

New provider method `articulation` returns native FK frames with `base`,
`elbow`, `end`, `q1`, `q2` and `u`. The sidecar uses actual
`black_book::kinematics::forward_kinematics` for both the one-link elbow model
and the two-link end-effector model. No kinematics is reimplemented in Python,
JavaScript or Soil.

## Numerical validation

- FK baseline `(0.7, -1.1)` → end
  `(1317.4787836862197, 410.5666818525008, 0) mm`;
  elbow `(764.8421872844884, 644.217687237691, 0) mm`.
- Target joint angles `(0.4, 0.9)`; target pose from provider FK.
- IK from zero: converged in `4` iterations.
- Position residual `2.351956839738459e-09 mm`.
- Orientation residual `6.951106357178105e-13 rad`.
- Articulation: `32` frames, `2` links/frame, `3` joints/frame.
- Final target `(1081.5602911788455, 967.5532535569482, 0) mm`.
- Last-good: invalid link length rejected; previous scene retained.

## Browser and media

Standalone Chromium test: WebGPU, NVIDIA Ampere, `1000 × 1000` square viewport
at `devicePixelRatio=2`, full-bleed presentation preset, no renderer chrome.
Six real pose captures plus GIF/MP4/WebM.

Exact PNG CIDs:

| File | CID |
|---|---|
| `robotics-articulated-pose-00.png` | `blake3:305b024f9ba5727ced347f559a638c8610a615620f4f4e78464c881dd42a77ad` |
| `robotics-articulated-pose-01.png` | `blake3:dc17d4ea7f14260a5d7c3d5de7502886f66792ca467b03219c1a4a716e863ec9` |
| `robotics-articulated-pose-02.png` | `blake3:d3fa888aa0d13f5aba5df7a784e448f209a620156509a6b42b6d636ccd648ed8` |
| `robotics-articulated-pose-03.png` | `blake3:608b9045767d7caad461aaf6b85bed358c6068728ffe9db1b30e9c8225bd1abf` |
| `robotics-articulated-pose-04.png` | `blake3:360faf999054f30f801082849b37aac29a510768fb02732d0be2b88015df71af` |
| `robotics-articulated-pose-05.png` | `blake3:7432dda96044baa671cd757cffbab8ee8cb61a52a4988e953870fd6e8d0ae99b` |
| `robotics-articulated.png` | `blake3:bd12b011cb23ea027c2090d8648ba9bc10aa8571470e7122ebacc587afbd91f9` |
| `robotics-articulated.gif` | `blake3:a8ab56702a3b6d57647b8cead082f830c754a507f2fff09263fcaba9049732d8` |
| `robotics-articulated.mp4` | `blake3:15d0e3e942ae871eb3017d6d7d3fb1542715ae557ac60aba8595c85093721ab2` |
| `robotics-articulated.webm` | `blake3:d6072188da95efa4344791514523254ae7a6d90438e6bfafe387db89d0087558` |

Executed notebook: `robotics/executed-RoboticsLab.ipynb`
`blake3:17930137ddeaba9adca7aa5c06f778c438a34dc26372a8c9073bb12f995aa9f8`

## Renderer change

`integrations/jupyter/mu_trajectory3d.js` now supports an optional typed
`soil.trajectory3d.articulation.v1` layer and optional `presentation` preset.
The articulation layer draws provider FK links, joint discs, labels and a
target ring; it contains no kinematics. Default scenes keep the previous
appearance.

## Verification

- RoboticsLab: executed `0` errors; `32` provider articulation frames; live
  FK/IK controls retained.
- EngineeringLabLive re-executed with the new provider lock: `0` errors.
- Static Journals verify: `OK 28 journals, 27 inventory notebooks, 11 landing files`.
- Existing cached `EngineeringLab.ipynb` untouched.
- No broad restart, no global install, no push/PR/merge.

## Blockers / limits

- Provider remains qualified in isolated roots only.
- Source export has no `.git` metadata; provenance is the source path + lock
  digest + crate version.
- This is a planar civil 2R arm; 3D joint-tree expansion remains `soil-ieu6`.
- No FEA/CFD/CAM/manufacturing-release claim. Civil only.
