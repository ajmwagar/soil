# EngineeringLab live + RoboticsLab — provider round-trip qualification

Date: 2026-12-13  
Branch: `feat/journals-transmog-provider-1213`  
Base provider work: `4ddeae6` / `8b2d546`

## What is new

- `EngineeringLabLive.ipynb` — live enclosure parameter updates through the
  installed `engineering` Loam command and the actual Transmog kernel/DFM.
- `RoboticsLab.ipynb` — live Black Book planar 2R FK/IK and Mu trajectory
  animation through the same provider.
- `scripts/live_engineering_browser.py` — browser controls call a local HTTP
  bridge that invokes the typed Loam command for every change; tight element
  screenshots, last-good failure test and cold-reopen scene.
- `scripts/browser_check_robotics_provider.py` — actual Chromium WebGPU
  play/seek/orbit/zoom check for the trajectory scene.
- Existing cached `EngineeringLab.ipynb` was not modified.

## Provider identity

```text
provider_id      fpl.engineering.native
provider_version 0.1.0
interface        fpl:engineering/native@0.1.0
kind             native-sidecar
lock_digest      c02226c63524a812a9c4cfeff8e696b2e76959a851fa4fc3fc1a85e04ab50529
signed           true
dev              false
```

The sidecar is the same qualified bridge: actual Transmog kernel/DFM/draft and
`black_book@f5a7c0b34635a48f29b70adad205995ca0f54dd2`.

## Engineering live measurements

Baseline authored enclosure:

- volume `34622.364526613404 mm³`
- triangles `1764`
- wall min/max `3.000 / 59.99999999999999 mm`
- DFM `4` findings: `1` blocker, `2` warnings, `1` note
- mesh hash `5e91e08dd93c460c`

Authored update: standard 5.0 mm through hole:

- volume `34592.323046863465 mm³` (`-30.041479749939 mm³`)
- triangles `1768` (`+4`)
- wall min `3.9978583499054583 mm`
- DFM `2` findings: `1` blocker, `0` warnings, `1` note
- removed rules: `flat-bottom-hole`, `non-standard-hole-diameter`
- setup count `2 -> 1`
- mesh hash `1cfabf4dce8de0ab`

Live pocket-width test at `15.0 mm` completed through the same provider and
produced a new mesh hash; the live control path is real IPC, not a cached
variant.

Last-good:

- malformed design and invalid pocket width were rejected by the provider;
- the browser and notebook both kept the previous scene/hash unchanged;
- `last_good_preserved=true` in `live/engineering-live-browser.json`.

## Robotics measurements

- FK baseline `(0.7, -1.1)` → `(1317.4787836862197, 410.5666818525008, 0) mm`
- FK target `(0.4, 0.9)` supplies the SE(3) target
- IK from zero: converged in `4` iterations
- position residual `2.351956839738459e-09 mm`
- orientation residual `6.951106357178105e-13 rad`
- trajectory: `20` actual provider FK samples, `1.0 s` Mu timeline
- Chromium WebGPU: play advanced to `0.446 s`, seek to `0.95 s`, orbit/zoom
  changed, screenshot captured

## Browser / cold reopen

- Engineering live: Chromium WebGPU on NVIDIA Ampere; baseline 4 findings,
  through 2 findings; last-good preserved; static cold scene rendered with
  `kind=mesh`.
- Robotics: Chromium WebGPU; `kind=trajectory`, one provider trail, 20 points;
  play/seek/orbit/zoom verified.
- Tightly cropped screenshots:
  - `live/engineering-live-browser-baseline.png`
  - `live/engineering-live-browser-through.png`
  - `live/engineering-live-browser-width15.png`
  - `live/engineering-live-browser-final.png`
  - `live/engineering-live-browser-cold.png`
  - `robotics/robotics-browser.png`

## Verification

- both notebooks executed with `0` error outputs;
- `EngineeringLabLive`: 9 code cells; `RoboticsLab`: 9 code cells;
- packages/transmog contract: `true`;
- `tend lock --check` / `tend context --check`: OK;
- static Journals verify: `OK 28 journals, 27 inventory notebooks, 11 landing files`;
- existing cached `EngineeringLab.ipynb` untouched.

## Deployment

- Preview notebook URLs:
  - `https://jupyter.fpl.dev/lab/tree/workbench/EngineeringLabLive.ipynb`
  - `https://jupyter.fpl.dev/lab/tree/workbench/RoboticsLab.ipynb`
- Preview root: `/home/ajmwagar/swiss-watch/jupyter-preview/root`
- Isolated Loam roots remain under
  `/home/ajmwagar/work/journals-transmog-provider-1213/.scratch/engineering-provider/`.
- No global install, no Jupyter restart, no user-data overwrite, no push/PR.

## Blockers / limits

- The provider is still qualified in isolated roots, not promoted globally.
- The Transmog source export has no `.git` metadata; provenance is the source
  export plus lock/crate hashes and `0.1.1-drafting`.
- Engineering live updates are single-body; multi-body designs are refused.
- The through-hole variant removes two drilling warnings but the pocket
  sharp-corner blocker remains by design; `dfm_verdict` remains `blocked`.
- No FEA, CFD, CAM toolpath, volume meshing or manufacturing release claimed.
- Civil engineering only; no weapon optimization, targeting or terminal effects.
