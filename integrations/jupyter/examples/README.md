# Executable Soil examples v1.0.0

Versioned notebooks for optional Spore/Jupyter documentation. They are real
tests, not rendered fixtures: a real Jupyter kernel executes each code cell and
`run_notebook_smoke.py` compares the actual typed MIME outputs with
`manifest.json`.

## Contents

```text
soil-core-v1.ipynb       canonical core examples
manifest.json            version, capability declaration, expected typed results
run_notebook_smoke.py    real jupyter_client runner; no evaluator
soil-media-immediate.ipynb  bundled portable multimedia example
rich-playground/1.0.0/   versioned rich-result example: table, PNG, audio/wav
presentation-namespace-v1.ipynb  presentation namespace + macroexpand before/after
presentation-namespace-manifest.json  expected typed results for that notebook
```

## Presentation namespace v1.0.0

`presentation-namespace-v1.ipynb` compares the low-level presentation call with
the `presentation:table` macro, then exercises `presentation:json`,
`presentation:plot`, VFS-backed `presentation:image`/`presentation:audio`, a
package `:use` import of `presentation`, and `macroexpand` output. It needs
`kernel.soil`, the low-level presentation/audio modules, `lib/presentation.soil`,
and `vfs.read` for the two artifact cells. Run it with
`run_notebook_smoke.py` and `presentation-namespace-manifest.json`.

## Rich playground v1.0.0

`rich-playground/1.0.0/` is the verified live rich-result example. It exercises
an HTML table, a PNG VFS chart, a bounded 0.6s/8000Hz deterministic WAV rendered
as standard `audio/wav` plus safe inline `<audio controls>`, persistent
redefinition, and typed load-error recovery. It requires:

```text
kernel.soil, presentation, vfs.read
text/html, image/png, audio/wav
```

The notebook uses explicit user execution only. Its preview is read-only,
sanitized HTML. VFS assets are referenced by path and digest.

## Declared requirements

`soil-core-v1.ipynb` requires only the canonical Soil kernel and presentation
functions:

```text
core/repl.soil
tools/devex/presentation.soil
tools/devex/audio.soil
```

No VFS, Loam image, MCP provider, network, credentials, or host capability is
required. It exercises actual `defun`, `defmacro`, `try-eval` typed conditions,
table/JSON rich results, and a Soil-calculated SVG plot.

## Expected typed results

```text
defun square            text/plain nil
(square 7)              text/plain 49
defmacro unless         text/plain nil
macroexpand unless      text/plain (if (not true) 1 2)
try-eval condition      text/html table + text/plain
condition JSON          application/json {kind: eval, message: ...missing...}
Soil SVG plot           image/svg+xml + text/plain
```

The manifest is the source of truth for the runner.

## Run

```sh
JUPYTER_PATH=/path/to/share/jupyter \
/path/to/python run_notebook_smoke.py \
  --jupyter-path /path/to/share/jupyter --clean-env
```

Or against the portable artifact’s installed kernelspec. The runner starts one
kernel, executes the notebook cells in order, compares actual outputs, and
shuts it down. Exit status is non-zero on any mismatch.

## Versioning

Examples are semantic-versioned. Any capability or expected-result change bumps
`version` in both the notebook metadata and `manifest.json`; old versions remain
valid for the kernel revision they declare. Do not add fake outputs to make a
notebook “look right” — update the example or record the blocker.
