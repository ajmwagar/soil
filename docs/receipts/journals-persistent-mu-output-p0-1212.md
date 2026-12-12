# P0 Journals persistent Mu output — 2026-12-12

Marbles: `journals-persistent-mu-output-p0`  
Branch: `feat/journals-persistent-mu-output-p0`  
Code commit: `437386b`  
Merge parent: `04fbea8` (science `da57b89` + observatory delivery `d13f43f`)  
Base release: `bc9883e` (`release/tend-runtime-journals-1211`)  
Coordinated lanes: release `262ea530…`, science `3114c95f…`  
Status: **live preview delivered and browser-verified; local commits only, not pushed.**

## Actual published workbench links

- https://jupyter.fpl.dev/lab/tree/workbench/WaveLab.ipynb
- https://jupyter.fpl.dev/lab/tree/workbench/ChaosLab.ipynb
- https://jupyter.fpl.dev/lab/tree/workbench/ProjectAnalytics.ipynb

These are the actual `/home/ajmwagar/swiss-watch/jupyter-preview/root/workbench/`
files, not isolated `_p0` copies. Existing WaveLab/ChaosLab files were backed
up before atomic replacement; no user notebook was deleted and no broad Jupyter
restart or shared-image reset was performed.

Deployed hashes:

| notebook | sha256 |
|---|---|
| WaveLab | `e2418e507b2b31ff8c9d86b94281f5bcc9844cce359d410d560f468f21570430` |
| ChaosLab | `ba1107332ed4a8288b5b5fc9d4fdba22ac1de4639bd01c36af52d4ee8d2736d5` |
| ProjectAnalytics | `0e97f9af161a7e75c74a0642f0f523634c1457689050caf2d7d451fed6a2722e` |

## Exact diagnosis

1. **The published notebooks had live widget outputs but no cold-reopen MIME.**
   WaveLab/ChaosLab saved only
   `application/vnd.jupyter.widget-view+json`, `application/json` and
   `text/plain`. JupyterLab preferred the widget view or JSON tree; the
   `application/json` tree is what the founder saw as “nothing useful” when the
   widget model was absent. The isolated executed copies
   (`artifacts/journals-scientific-showcase-1212/executed/*.ipynb`) had metadata
   keys only `kernelspec`, `language_info`, `soil_journal` — **no saved
   `widgets` state**. The actual workbench copies matched those isolated bytes.
2. **Saved anywidget state was incomplete even when materialized.** The
   canonical Mu widget references an `IPY_MODEL_…` LayoutModel; the first
   materialization omitted that model. The P0 materializer now saves both the
   AnyModel and its LayoutModel.
3. **Old gallery/scientific kernels logged unhandled Comm traffic.**
   Recent server log before the P0 kernel:
   `[IPKernelApp] WARNING | Unknown message type: 'comm_open'` and
   `'comm_msg'`. The new `soil-mu-p0-1212` kernels start, attach and execute
   without those warnings in the recent startup/attach log. The remaining
   `debug_request NotImplementedError` is a non-fatal Jupyter debugger control
   request, not a plot or Comm failure.
4. **ProjectAnalytics was not actually deployed.** It existed only on the
   observatory delivery branch; it is now merged, cataloged, executed and
   deployed at the workbench path above.

## What was fixed

- Every Mu plot now emits:
  - typed `application/vnd.mu.present.v1+json` (`soil.mu.plot.v1`);
  - deterministic `image/svg+xml`;
  - deterministic `image/png` via the existing `rsvg-convert`;
  - `text/plain`;
  - the live `application/vnd.jupyter.widget-view+json`.
- The plain `application/json` MIME is intentionally removed from Mu display
  data so JupyterLab does not prefer its JSON tree over the saved image.
- Static SVG/PNG are generated from the same canonical typed spec. No second
  evaluator, resolver or interactive renderer was added.
- Saved widget state includes the referenced LayoutModel. Interactive
  pan/zoom/hover remains the canonical `MuPresent` widget when a kernel/widget
  manager is attached.
- Failed reactive recompute keeps the previous successful spec and static
  fallback, sets widget status to `stale: …`, and emits an explicit visible
  “Stale last-good output” note. Mutating cells are still refused before replay.
- Deployment verifier checks the actual deployed notebooks for typed spec,
  SVG/PNG/text fallback, saved widget model and LayoutModel.

## Verified behavior

Actual authenticated links, live kernel attached:

| notebook | Mu cards | controls | errors | interaction proof |
|---|---:|---:|---:|---|
| WaveLab | 3 | 3 | 0 | wavelength 0.02→0.03 changed field fill `rgb(32,159,136)`→`rgb(34,146,139)` |
| ChaosLab | 2 | 3 | 0 | rho 28→35 changed table; final separation `21.41134543117444` |
| ProjectAnalytics | 2 | 1 | 0 | typed KPI/status/trend view rendered |

Actual deployed bytes, cold reopen with **no kernel**:

| notebook | static images | SVG | cards | errors |
|---|---:|---:|---:|---:|
| WaveLab | 3 | 1 | 0 | 0 |
| ChaosLab | 2 | 1 | 0 | 0 |
| ProjectAnalytics | 2 | 0 | 0 | 0 |

The cold screenshots show the heatmap, standing-wave/double-slit lines and
ProjectAnalytics tables with no kernel. Interactive controls are not available
without a widget manager; when a kernel is attached the canonical widget is
used. This limitation is explicit rather than hidden.

## Tests and receipts

- `integrations/jupyter/journals/ci.sh`: **130 tests OK, 24 skipped**; static
  verify **OK 20 journals, 19 inventory notebooks, 11 landing files**.
- `verify_persistence.py --root …`: **OK 7 typed Mu outputs across 3 deployed
  notebooks**.
- Tend context check: OK; combined 17-source context with numerics, waves,
  metrics and observatory packages.
- `lib/tests/numerics.soil` → `true`; `lib/tests/waves.soil` → `true`.
- New tests cover SVG/PNG/text fallback, typed spec retention, saved widget
  state + LayoutModel, failure preserving last-good spec and visible stale
  status.

Logs: `journals-ci.log`, `verify-persistence.log`, `tend-context-check.log`,
`kernel-start-attach-recent.log`, `numerics-contract.log`, `waves-contract.log`.

## VFS evidence (FPL, `avery@fpl.dev`)

Prefix: `artifacts/transcripts/journals-p0-persistent-output-1212/`

| attachment | content id |
|---|---|
| actual-WaveLab.png | `blake3:33ac49a724b9a082bbeee9a478b1b3ede7f134ef64c7db83a089fd8d511faba9` |
| actual-ChaosLab.png | `blake3:f04eabdb55adb7c27658ca4f987de58666d9a5016cfc035c15a07d83e54a1b2e` |
| actual-ProjectAnalytics.png | `blake3:d62c7c750ad890e859a89b1a12c1abd966616321d51575869053a3d6e12ebdfc` |
| cold-actual-WaveLab.png | `blake3:88cf8416b1fd0c91ac6e65278ea0ba50d9a377b9770b3e92127a22bf48de5bc6` |
| cold-actual-ChaosLab.png | `blake3:9ea006f6246168f2e89cb15149361d31a8d25c7ac25f844feac890b5f3a0437d` |
| cold-actual-ProjectAnalytics.png | `blake3:fc7afff5e677e41fc258bfe204f82a10936dc09775657d5f10b0354e38a239dc` |

Full local evidence:
`/home/ajmwagar/artifacts/journals-p0-persistent-output-1212/`.

## Remaining deployment blockers / honest limits

- This lane has **no push credential**. `437386b` is a local commit; release
  worker `262ea530…` must publish/integrate it. No public production promotion
  is claimed.
- The `soil-mu-p0-1212` kernelspec and `/tmp/loam-p0-1212` image root are a
  host-local preview lane. They must be moved to an immutable versioned image
  and owned spec before a durable production rollout.
- `verify.py --root` still reports pre-existing deployed hash drift for unrelated
  `Showcase` and `LiveImage` files; the P0 persistence verifier and the catalog
  source gate pass.
- No broad Jupyter restart, no shared `journals-mu-tend` reset, no secret was
  written to a notebook, and no mutating cell was auto-replayed.
