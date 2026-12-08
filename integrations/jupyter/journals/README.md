# Stable canonical workbench journals

Stable image associations are authored in `images.soil` using the one image
primitive; JSON remains the existing `image-links.json`/notebook interchange.

Stable source journals live in this directory. Executed copies live under the
Jupyter root `workbench/` and are referenced by `catalog.json`. Existing
numbered/user notebooks are retained in place; nothing is moved or deleted.

| Journal | Stable URL | Kind |
|---|---|---|
| Core | `https://jupyter.fpl.dev/lab/tree/workbench/Core.ipynb` | live Soil |
| Present | `https://jupyter.fpl.dev/lab/tree/workbench/Present.ipynb` | live Soil |
| Signal | `https://jupyter.fpl.dev/lab/tree/workbench/Signal.ipynb` | live Soil |
| LoamSession | `https://jupyter.fpl.dev/lab/tree/workbench/LoamSession.ipynb` | existing Desktop native image |
| WorktreeImage | `https://jupyter.fpl.dev/lab/tree/workbench/WorktreeImage.ipynb` | isolated worktree patch/call |
| LiveImage | `https://jupyter.fpl.dev/lab/tree/workbench/LiveImage.ipynb` | external named image, shared kernel eval |
| RecordsReadonly | `https://jupyter.fpl.dev/lab/tree/workbench/RecordsReadonly.ipynb` | read-only soil:records fixture |
| FplScrum | `https://jupyter.fpl.dev/lab/tree/workbench/FplScrum.ipynb` | read-only FPL scrum/burndown |
| ContactGraph | source template only | private Personal records/LinkedIn |
| MuPreview | `https://jupyter.fpl.dev/lab/tree/workbench/MuPreview.ipynb` | Mu gallery, typed plot specs + Present Comm |
| SalesPipeline | `https://jupyter.fpl.dev/lab/tree/workbench/SalesPipeline.ipynb` | read-only Twenty provider; unavailable state |

Source notebooks are output-free and carry stable cell IDs. Executed notebooks
are separate receipts with actual outputs. `Signal` is the minimal first proof:
a function of editable `scale` produces an in-memory list, and `p:plot*` derives
the SVG directly from it. No VFS artifact read, external data, hardcoded row, or
Python computation is used.

`LoamSession` binds the named declaration to the existing Desktop image through
the canonical DevEx VFS link (`projects/fpl/mycelium/image-links.json`,
`grants_access:false`) and the existing `mycelium.jupyter.image_picker.policy.v1`
scopes. It is bind-only: no image is started, stopped, registered, or promoted.
The folded setup also records the worktree lineage checkpoint, Tend manifest
context, and Gitmycd source-evidence policy. Actual cells show `(inspect)`
generation 1, `(call)` probe 0, local detach, reconnect to the same `dev` image
and generation 1, then the typed gap: native `loamd` rejects arbitrary Soil
source with `unsupported image repl command`. It does not treat patch as eval.

`WorktreeImage` binds the existing isolated native patch lane `journals-wt-a` /
`iso-a` and the actual isolated worktree checkpoint
(`vfs://fpl/artifacts/journals/loam-session/worktree-checkpoint.json`, base
`dabe2f20…`, worktree `4bfd717c…`, VFS delta `app.soil`). Its cells show inspect
generation 1, a patch sent with expected generation 1 advancing to generation 2
(`override_value=7`), `(call)` observing probe 7, and inspect at generation 2.
This is bounded sequential safe-point patch/call, not arbitrary eval, not
blue/green, and not automatic promotion. A separate two-client runtime check
proves the stale CAS refusal: expected 2, current 3.

GPU, Mu, and Inference are deliberately **not published** as journals:
GPU lacks an authorized canonical `wasi:webgpu` host grant/dispatch; Mu still needs the richer same-image UI/event layer; Inference has no authorized
persistent surface in this set. See `catalog.json`.

The stable route/catalog is represented by `catalog.json`; the app owner must
catalog the stable `workbench/` paths without breaking old links.

`LiveImage` is the minimal visible shared-state proof. It explicitly labels the
runtime as external `core/image + tools/image/main`, not native closed `loamd`.
Kernel A defines `live-shared/value` to 10; a fresh kernel B attached to the same
named image reads 10 and updates it to 11; A reads 11; A detaches locally; B still
reads 11. The image/session is `soilimg-fpl-journals-live-image-e15e3deb49626a8f`.
Source loading/checkpoint remains a separate limitation and is not part of this
basic attach/eval proof. The same notebook also renders an actual `p:table*`
table and `p:plot*` SVG from live image computation, proving the reusable
presentation library and rich Jupyter outputs through the same external image.

`RecordsReadonly` is a separate read-only records handle. It binds the existing
native image `journals-records` (`fpl/dev/journals`, principal `avery@fpl.dev`)
for identity and executes only the bounded WIT call
`soil:records/scan(collection, cursor, limit)` against a real records SQLite
backend. The collection is fixed to `journals.measure`; writes are rejected
before the runtime and a personal/cross-Desktop collection is rejected. The
notebook is explicitly a fixture because no compatible non-sensitive production
read scope was available. It renders the returned rows as a typed table and SVG.

`FplScrum` reads the authorized `fpl/avery/marbles` book through the bounded
`soil:records/scan("", nil, 30000)` WIT call and reports real timestamped issue
history. Parameters: project, timezone, start, end, as-of, status filter and
group-by. The current actual run uses `mycelium-program`,
`America/Los_Angeles`, `2026-11-01..2026-12-09`, as-of `2026-12-08`: 33 issues,
24 open at as-of, 33 scope additions, 9 completed, 0 reopened, 0 missing created
events, input revision `1796765597127`. The `Run` cell is explicit; the
`Reset view` cell only sends notebook `clear_output` and never resets the shared
image. Reopen timestamps are not recorded by the source and are reported as
missing historical coverage rather than invented.

`ContactGraph.ipynb` is a private source template, not an executed public Journal.
It contains no contacts or LinkedIn data, uses only the authorized Personal
Records book `personal/avery/contacts` when an owner-supplied handle exists, and
refuses scraping or assumed access. Private outputs are governed by the source
ACL and are not committed to FPL Git; the template explicitly shows missing data.

`MuPreview` is a small Mu preview over the existing external Loam image. It uses
standard Jupyter Comm/ipywidgets for waveform select, amplitude/frequency sliders
and a date range, and the reusable `lib/mu.soil` library for actual image-side
computation. The visual is the existing `presentation:plot*` SVG. Two changed
inputs (`1.0/4` and `2.0/8`) were executed against the same image with distinct
source hashes. Hover tooltip, click selection, zoom/pan and browser-side Comm
verification remain unsupported because the merged Mu/Canvas Jupyter renderer and
pointer contract do not yet exist; this does not claim a new renderer.

`SalesPipeline` uses only the existing installed `fpl.twenty` MCP provider and the
Twenty federation read operations; no Twenty WIT package exists, so none was
invented. The current provider lease is unavailable:
`no secret stored at geode://twenty/fpl/...-read`. The Journal reports
`status: unavailable`, zero counts, no stages/values/probabilities, and no funnel
bars. It does not query a CRM database, use credentials in the notebook, or call a
write/outreach operation. Authorized provider data would be used only when the
same provider returns a real schema and records.

`MuPreview` is now a four-example Mu gallery: function/sine, multi-series,
linked scatter, and bars. Each visible Soil cell is independent and returns a
typed `soil.mu.plot.v1` spec from the versioned `lib/mu.soil` Tend library. The
versioned `MuPresent 0.2.0` Comm renderer draws the Mu card/frame, axes, units,
legend, linked table, hover/click selection, zoom/pan, reset, and SVG export.
Browser verification: four cards rendered, scatter table click selected `gamma`
and updated `selection 2`. Heatmap/contour and a native Mu WIT renderer remain
unsupported.
