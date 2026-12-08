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

`LoamSession` is a declarative **named image** journal. Its folded declaration
resolves `journals/loam-session` inside Desktop `fpl` / project `journals` /
execution `live-dev` to one stable image id. The kernelspec acquires or attaches
that id through the existing `loamd` external-image lifecycle; creation is
single-flight and an existing image is checked for spore, actor, context, grants
and manifest/lock freshness before reuse. The setup also shows the live status
cell, so the resolved image/session is visible without a separate command.

The handle is local and RAII: detach/close releases only that client. The shared
persistent image keeps running for other Jupyter, REPL or agent clients. The
current external `core/image` runtime has no idle/lease expiry, generation
counter, fork, or in-image dependency reload, so those controls fail closed;
it supports status/inspect, checkpoint (the canonical loaded-source snapshot),
restore/load, reload (reported unimplemented), and destructive reset via
`stop` + `start`. Reset requires a configured grant, expected `started_ms:pid`
epoch CAS, and explicit shared-state confirmation. A stale handle rejects with a
typed `LoamImageStale` error; `(loam/image reattach)` is the explicit recovery.

Actual proof: two Jupyter kernels attach the same named image, a definition in
one is read in the other, one detaches and the other still evaluates, an
authorized reset increments the epoch, the old client is rejected, explicit
reattach works, and a different actor gets `ImageMismatch`. The notebook leaves
`live/version` at `2` and the same image returns `2` through `loamd image eval`.
The diagnostic cell returns the typed `unterminated list at byte 15` error.

GPU, Mu, and Inference are deliberately **not published** as journals:
GPU lacks an authorized canonical `wasi:webgpu` host grant/dispatch; Mu still needs the richer same-image UI/event layer; Inference has no authorized
persistent surface in this set. See `catalog.json`.

The stable route/catalog is represented by `catalog.json`; the app owner must
catalog the stable `workbench/` paths without breaking old links.
