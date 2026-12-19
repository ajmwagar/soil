# Repository audit: what belongs in `ajmwagar/soil`

Status: split executed. Date: 2026-12-18.
Snapshot audited: `origin/master` at `6bdbf357`.

The Jupyter/journals surface moved to
[`ajmwagar/soil-jupyter`](https://github.com/ajmwagar/soil-jupyter); this
document records the original audit and the resulting boundary.

Result after the split: the Soil tree dropped from 1,048 tracked files to 507,
from 119 Python files to 10, and from 60 notebooks to 0. The Jupyter kernels,
journals, artifacts, receipts, and journal scripts remain in
`ajmwagar/soil-jupyter` (with `ajmwagar/soil` pinned as its `soil/` submodule).
The provider Spores (`engineering-native`, `engineering-soil`, `symengine-math`),
their fixtures, and `test-soil-provider-image.sh` moved to `ajmwagar/spores`.

Soil is the language, compiler, standard library, WIT contracts, examples,
language tests, package manifests, and the canonical site/DevEx tooling. It is
not the Jupyter product surface, a notebook evidence archive, or a binary
distribution. The repository currently carries all of those, which makes the
canonical tree much larger and noisier than the language requires.

This audit inventories the tracked tree and separates what should stay from
what should move (principally to `ajmwagar/soil-jupyter`) or be removed.

## Measured inventory

1,048 tracked files, about 37 MB of file content.

| Path | Files | Size | Role | Verdict |
|---|---:|---:|---|---|
| `artifacts/` | 228 | 16.85 MB | Executed notebook/journal evidence, screenshots, logs, media, and copied sources | **Move to soil-jupyter / artifact store; remove from Soil** |
| `integrations/jupyter/` | 261 | 10.25 MB | Jupyter kernels, launch/install tooling, example notebooks, journals, rendered evidence, Jupyter tests | **Move wholesale to `ajmwagar/soil-jupyter`** |
| `spores/` | 49 | 6.82 MB | Spore manifests/sources plus checked-in binaries | **Keep manifests/sources; stop tracking release binaries** |
| `tests/` | 129 | 0.82 MB | Language, std, WIT, package, and host-fixture tests | **Keep** |
| `site/` | 45 | 0.61 MB | soil-lang.org site and REPL assets | **Keep** (port its two Python build helpers) |
| `scripts/` | 84 | 0.32 MB | Test drivers, install/build/component scripts, journal/notebook scripts | **Split: keep core drivers, move journal scripts, port Python helpers** |
| `examples/` | 39 | 0.29 MB | Core, std, UI, Lisp examples | **Keep** |
| `docs/` | 57 | 0.27 MB | Language, compiler, package, Spore, library, and receipt notes | **Keep core docs; move journal receipts** |
| `tools/` | 48 | 0.24 MB | Tend, LSP, REPL, image, witgen, DevEx | **Keep; port DevEx/LSP Python helpers** |
| `compiler/`, `core/`, `std/`, `wit/` | 51 | 0.32 MB | The language implementation and contracts | **Keep** |
| `lib/`, `packages/` | 38 | 0.23 MB | Reusable Soil libraries and Tend package manifests | **Keep language libraries; decide journal-only packaging** |
| `data/` | 2 | 0.03 MB | Observatory snapshots | **Move with journals or mark as generated** |
| Root manifests/guards | 10 | <0.01 MB | README, licenses, Tend context/locks, bootstrap pin, toolchain | **Keep; split `journals-runtime` manifests** |

## Python and Jupyter footprint

- **119 Python files / 22,030 lines** and **60 notebooks**.
  - **75 Python files + 46 notebooks** are inside `integrations/jupyter/`.
  - **11 Python files + 14 notebooks** are inside `artifacts/`.
  - **33 Python files** remain outside those trees.
- **30 shell scripts outside Jupyter** invoke `python3` (mostly inline
  JSON/byte/bytecode helpers), plus the two under `integrations/jupyter/`.
- Python is not the implementation language of Soil. The remaining core uses
  are build/CI glue, not the language runtime. The canonical repository should
  not require Python to build or test itself.

### Python outside `integrations/jupyter/` and `artifacts/`

| Group | Files | Recommendation |
|---|---|---|
| Journal/notebook generators, renderers, browser qualifiers, image-runtime checks | `scripts/browser_check_*.py`, `scripts/build-*.py`, `scripts/check-notebook-language.py`, `scripts/engineering_live_support.py`, `scripts/generate-*-scene.py`, `scripts/live_engineering_browser.py`, `scripts/measure-wavelab-interaction.py`, `scripts/publish-wavelab-animation.py`, `scripts/qualify_*.py`, `scripts/render-*.py`, `scripts/soil_browser_eval.py`, `scripts/test-image-runtime-contract.py`, `scripts/verify-live-image-reattach.py` | **Move to `ajmwagar/soil-jupyter`** |
| Compiler byte-list to Wasm | `scripts/bytes-to-wasm.py` | **Keep behavior, rewrite without Python** (small shell/Node/Soil converter) |
| WIT discovery generator | `scripts/wit-discovery.py` | **Port to Soil or Node**; it is part of core tooling and has core tests |
| Site generation | `site/gen-examples.py`, `site/enhance.py` | **Port to Node** (the site already uses Node for link checking) |
| DevEx descriptors/media | `tools/devex/{compile_condition,frame_sequence,kitty_present,mcp_media,media_fetch}.py` | **Port to Soil or Node**; they are canonical DevEx tools |
| LSP smoke test | `tools/lsp/smoke.py` | **Port to Shell/Node** |
| Inline `python3 -` heredocs | 30 shell scripts under `scripts/`, `site/`, `spores/` | **Replace with Node/Shell/Soil helpers** as part of the no-Python pass |

### Jupyter/Journals references that must be untangled

Moving Jupyter out is not just a directory delete. These Soil-side references
point into it:

1. `.github/workflows/journals.yml` runs the notebook language gate and
   `integrations/jupyter/journals/ci.sh`. Move the workflow to soil-jupyter.
2. `journals-runtime.tend.soil` declares a path dependency on
   `integrations/jupyter/journals/packages/runtime`, and `tend.lock.json` /
   `tend.context.soil` embed that path and its hashes.
   - Keep reusable libraries in Soil.
   - Move the journal runtime package and journal manifests/locks to
     soil-jupyter, or move only the tiny runtime package to `packages/` and
     regenerate locks. Do not leave Soil's root Tend lock pointing into a moved
     or deleted directory.
3. `lib/presentation.api.json` lists four `integrations/jupyter/examples/*.ipynb`
   paths. Update these to external links once the notebooks move, or host the
   examples in Soil under a non-Jupyter name.
4. `lib/README.md`, `packages/README.md`, `docs/libraries/*.md`, and
   `docs/receipts/*journals*` / `mu-observatory*` reference Jupyter paths.
   Move journal receipts to soil-jupyter and keep core library documentation in
   Soil pointed at Soil-owned sources.
5. `packages/{engineering,metrics,observatory,transmog}` and the matching libs
   have core tests, but their primary consumer is Journals. Decide whether they
   are general Soil packages (keep) or journal product packages (move with the
   journal runtime); do not move them silently.
6. `tests/` has no direct Jupyter dependency; the remaining dependency is through
   the journal-specific scripts and docs listed above.

## Binaries and generated content

Snapshot of release/build artifacts at audit time (provider entries since moved to `ajmwagar/spores`):

| File | Size | Issue |
|---|---:|---|
| `spores/engineering-native/bin/transmog-engineering-host` | 4.91 MB | Host binary checked into source tree |
| `spores/engineering-soil/module.wasm` | 0.71 MB | Compiled Spore module without adjacent source in the same package |
| `spores/marbles/module.wasm` | 0.60 MB | Compiled Spore module |
| `spores/engineering-native/consumer/module.wasm` | 0.24 MB | Compiled fixture/consumer module |
| `spores/engineering-native/module.wasm` | 0.18 MB | Compiled Spore module |
| `site/repl/soil_repl_wasm_bg.wasm` | 0.38 MB | Generated wasm-bindgen asset; confirm build provenance |
| `tests/fixtures/engineering-image-native/module.wasm` | 0.67 MB | Large binary fixture |

Recommendation: keep small source fixtures and manifests; publish binaries as
release assets or build them in CI from pinned sources. If a binary is truly a
required test fixture, document its provenance and keep it as small as
possible. `artifacts/` (16.85 MB, including 14 notebooks and 39 PNGs) is
generated evidence and should not be tracked in the language repo at all.

## Concrete split plan

1. **Create `ajmwagar/soil-jupyter`** and move:
   - `integrations/jupyter/` (all kernels, launches, journals, examples, tests,
     evidence)
   - `artifacts/` (or move to an external artifact/VFS store)
   - journal/notebook scripts from `scripts/`
   - `.github/workflows/journals.yml`
   - journal receipts from `docs/receipts/`
   - journal runtime package + `journals-runtime.tend.soil` /
     `tend.lock.json` / `tend.context.soil`, or regenerate Soil-owned manifests
     after moving the runtime package
   - `data/observatory/` snapshots if they remain only journal inputs
2. **Fix Soil-side references** listed above, update the README's "What is here"
   table and docs links, and ensure the existing `smoke`/`pages` workflows still
   pass.
3. **Remove Python from core Soil in a follow-up PR** after the journal scripts
   are gone: replace `scripts/bytes-to-wasm.py`, `scripts/wit-discovery.py`,
   `site/*.py`, `tools/devex/*.py`, `tools/lsp/smoke.py`, and the inline
   `python3` heredocs with Node/Shell/Soil equivalents. Add a
   `scripts/check-no-python.sh` guard parallel to `scripts/check-no-rust.sh`
   once the port is complete.
4. **Stop tracking generated binaries** and document how each Spore/site asset
   is built and released.
5. **Ignore local worktrees** (`.worktrees/`) so development checkouts do not
   show up as repo content.

## What stays

`compiler/`, `core/`, `std/`, `wit/`, `examples/`, `tests/`, `lib/`,
`packages/` (subject to ownership review), `tools/` (Tend/LSP/REPL/image/witgen/
DevEx), `site/`, core `scripts/`, core `docs/`, root manifests, licenses, and
the bootstrap pin. Soil remains self-describing as a Lisp-to-Wasm language
project with no Python or Jupyter dependency in its core build and test path.
