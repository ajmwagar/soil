# Hysteresis live Desktop/Project proof — 2026-12-11

Notebook: `workbench/HysteresisLive.ipynb`  
Kernel: `soil-hysteresis-readonly`  
Renderer: canonical `MuPresent 0.4.0` (SVG first paint)  
Source: `integrations/jupyter/hysteresis_kernel.py` + `HysteresisLive.ipynb`  
Book: `fpl/avery/marbles` (read-only)

## Actual source read

- Query: paged `soil:records/scan` with the cursor returned by Records.
- Pages: 6; entries: 22,976; read at `2026-12-11T16:54:58Z`; source revision `1797007803`.
- Canonical project IDs: **29**; issues: **1,609**; events: **11,910**; dependencies: **1,193**.
- Freshness: manual reread after a 15s in-kernel cache; no background polling.

Top projects by total Marbles issues: `mycelium` 421, `jarvis` 314,
`shared-infra` 258, `bifrost` 117, `mycelium-program` 110.

## Social-1

Requested as a canonical project ID. **No `marbles.project@1` record exists** for
`Social-1`; the notebook reports `unavailable` and does not invent a slug.
Related Marbles context is labelled: 38 issues mention Social-1 in title or
description; nearest canonical project is `verk` with 27 issues
(24 open, 3 blocked). The detail table is the authoritative unavailable receipt.

## Activity

Real `marbles.marbles_event@1` counts for the last 14 days: 918 created,
192 closed.

## Browser verification

Actual authenticated JupyterLab run, three Mu cards:

| Card | Marks | Table rows |
|---|---:|---:|
| FPL Desktop · Marbles projects | 13 rects | 30 |
| Social-1 · project record unavailable | 7 rects | 10 |
| FPL Desktop · Marbles activity · 14d | 2 paths | 28 |

Hover tooltip visible (`fpl · 11.0, 24.0`), table row selection works, CSV export
271 B, light/dark/narrow captures exist, and there is no horizontal overflow.
Screenshots are under `evidence/hysteresis-live-1211-*.png`.

## Tests

- `python3 -m unittest integrations/jupyter/tests/test_hysteresis_kernel.py`:
  deterministic transform, Social-1 unavailable, activity buckets and form gates.
- Live kernel qualification: `hysteresis-live-qualification-1211.json`,
  **1 notebook / 3 cells passed, 0 failed, 0 blocked**.
- Full `ci.sh`: 91 tests passed, 24 environment skips; static catalog gate OK.

## Safety

Read-only only. The kernel rejects arbitrary source, unauthorized desktops,
out-of-range activity windows and writes. No image mutation, no new backend,
no mock data, no raw HTML.
