# Hysteresis live Desktop/Project proof — corrected 2026-12-11

Notebook: `workbench/HysteresisLive.ipynb`  
Kernel: `soil-hysteresis-readonly`  
Renderer: canonical `MuPresent 0.4.0` (SVG first paint)  
Source: `integrations/jupyter/hysteresis_kernel.py` + `HysteresisLive.ipynb`  
Book: `fpl/avery/marbles` (read-only)

## Correction

Social-1 is a **child of Verk**, not a top-level project. The exact child
identity is **`verk-social-1`**, read from the existing Mycelium model-project
preset (`swiss-watch/model-project-fixture-verk-social-1/project.json` and
`model-project.json`). The preset is explicitly **fixture-only / `live:false`**;
this receipt does not claim a live project record. No top-level Social-1
project was created and no Verk issues were reassigned.

## Actual source read

- Paged `soil:records/scan` against `fpl/avery/marbles`.
- 6 pages, 23,035 entries, read at `2026-12-11T22:58:24Z`, source revision `1797029562`.
- 29 canonical Marbles project IDs, 1,610 issues, 11,940 events.
- Freshness: manual reread after 15s cache; no background polling.

## Tree and scope

| Level | Scope | Counts |
|---|---|---:|
| Desktop | FPL | 29 projects |
| Parent | `verk` rollup | 27 issues: 24 open, 3 blocked |
| Child | `verk-social-1` (Social-1) | 6 exact linked Marbles IDs, all found: 6 open |
| Child record | Mycelium model-project preset | `fixture-only`, `live:false` |

Child-specific Marbles IDs, selected only by exact linkage:

`verk-7e47`, `verk-4npx`, `verk-zgmv`, `verk-uasi`, `verk-22nt`, `verk-c6mn`.

The parent `verk` rollup is shown separately and is **not** counted as child
ownership. No issue title/description keyword matching is used.

## Browser verification

Actual authenticated JupyterLab run, four Mu cards:

| Card | Marks | Table rows |
|---|---:|---:|
| FPL → Verk → Social-1 | 3 bars | 17 |
| FPL Desktop · Marbles projects | 13 bars | 30 |
| `verk-social-1` · selected child dashboard | 7 bars | 18 |
| FPL Desktop · Marbles activity · 14d | 2 line paths | 28 |

Verified:

- tree table shows `FPL Desktop → Verk → Social-1`
- child table shows `Social-1 → verk-social-1`, `fixture-only`, parent rollup 27, exact IDs 6/6 found
- table-row selection works
- CSV export works (832 B)
- light/dark/narrow captures, no horizontal overflow
- selection ring no longer emits NaN for non-numeric table rows (regression test added)

Screenshots are under `evidence/hysteresis-live-1211-*.png`.

## Tests

- `python3 -m unittest integrations/jupyter/tests/test_hysteresis_kernel.py`: exact child identity, parent/child separation, exact task linkage, missing-catalog gap, form gates.
- `python3 -m unittest integrations/jupyter/tests/test_mu_present.py`: renderer regression, including non-numeric table selection.
- Live kernel qualification: **1 notebook / 4 cells passed, 0 failed, 0 blocked**.
- Full `ci.sh`: 94 tests passed, 24 environment skips; static catalog gate OK.

## Safety

Read-only only. The kernel rejects arbitrary source, unauthorized desktops,
out-of-range activity windows and writes. No image mutation, no new backend,
no mock Marbles data, no raw HTML, no top-level Social-1 creation, no Verk issue
reassignment.
