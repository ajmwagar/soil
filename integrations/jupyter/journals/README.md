# Stable canonical workbench journals

Stable source journals live in this directory. Executed copies live under the
Jupyter root `workbench/` and are referenced by `catalog.json`. Existing
numbered/user notebooks are retained in place; nothing is moved or deleted.

| Journal | Stable URL | Kind |
|---|---|---|
| Core | `https://jupyter.fpl.dev/lab/tree/workbench/Core.ipynb` | live Soil |
| Present | `https://jupyter.fpl.dev/lab/tree/workbench/Present.ipynb` | live Soil |
| Signal | `https://jupyter.fpl.dev/lab/tree/workbench/Signal.ipynb` | live Soil |
| LoamSession | `https://jupyter.fpl.dev/lab/tree/workbench/LoamSession.ipynb` | live external core/image |

Source notebooks are output-free and carry stable cell IDs. Executed notebooks
are separate receipts with actual outputs. `Signal` is the minimal first proof:
a function of editable `scale` produces an in-memory list, and `p:plot*` derives
the SVG directly from it. No VFS artifact read, external data, hardcoded row, or
Python computation is used.

`LoamSession` is bound to the existing isolated `live-dev` image through the
current `loamd` external-image JSON path and the canonical
`core/image + tools/image/main` evaluator. The setup heading is collapsible and
records image id, context, principal, mode, session, explicit attach/resume, and
no auto-execution. The image is **external mode**, not the native `loamd`
compiled-image path; the notebook and native image REPL observe the same session.
Its two definition/eval cells leave `live/version` at `2`, and the same image
returns `2` through `loamd image eval`. The diagnostic cell returns the typed
`unterminated list at byte 15` load error.

GPU, Mu, and Inference are deliberately **not published** as journals:
GPU lacks an authorized canonical `wasi:webgpu` host grant/dispatch; Mu still needs the richer same-image UI/event layer; Inference has no authorized
persistent surface in this set. See `catalog.json`.

The stable route/catalog is represented by `catalog.json`; the app owner must
catalog the stable `workbench/` paths without breaking old links.
