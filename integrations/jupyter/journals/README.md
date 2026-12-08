# Stable canonical workbench journals

Stable source journals live in this directory. Executed copies live under the
Jupyter root `workbench/` and are referenced by `catalog.json`. Existing
numbered/user notebooks are retained in place; nothing is moved or deleted.

| Journal | Stable URL | Kind |
|---|---|---|
| Core | `https://jupyter.fpl.dev/lab/tree/workbench/Core.ipynb` | live Soil |
| Present | `https://jupyter.fpl.dev/lab/tree/workbench/Present.ipynb` | live Soil |
| Signal | `https://jupyter.fpl.dev/lab/tree/workbench/Signal.ipynb` | live Soil |

Source notebooks are output-free and carry stable cell IDs. Executed notebooks
are separate receipts with actual outputs. `Signal` is the minimal first proof:
a function of editable `scale` produces an in-memory list, and `p:plot*` derives
the SVG directly from it. No VFS artifact read, external data, hardcoded row, or
Python computation is used.

GPU, Mu, and Inference are deliberately **not published** as journals:
GPU lacks an authorized canonical `wasi:webgpu` host grant/dispatch; Mu lacks a
general-eval bridge to the same Loam image; Inference has no authorized
persistent surface in this set. See `catalog.json`.

The stable route/catalog is represented by `catalog.json`; the app owner must
catalog the stable `workbench/` paths without breaking old links.
