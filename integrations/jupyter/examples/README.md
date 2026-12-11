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
live-oscillator-v1.ipynb   live parameterized oscillator, FFT, scope, audio, GPU probe
live-oscillator-manifest.json  expected typed results for the live oscillator
soil-gpu-lab-v1.ipynb       PRESENTATION-ONLY: pre-baked worker GPU frame readback
soil-gpu-lab-manifest.json  expected typed results for the GPU readback lab
soil-audio-lab-v1.ipynb     PRESENTATION-ONLY: pre-baked WAV waveform/FFT readback
soil-audio-lab-manifest.json  expected typed results for the audio readback lab
```

## Presentation namespace v1.0.0

`presentation-namespace-v1.ipynb` compares the low-level presentation call with
the `presentation:table` macro, then exercises `presentation:json`,
`presentation:plot`, VFS-backed `presentation:image`/`presentation:audio`, a
package `:use` import of `presentation`, and `macroexpand` output. It needs
`kernel.soil`, the low-level presentation/audio modules, `lib/presentation.soil`,
and `vfs.read` for the two artifact cells. Run it with
`run_notebook_smoke.py` and `presentation-namespace-manifest.json`.

## Presentation Tend package

The examples use `lib/presentation.soil` package `presentation` v0.1.0 from
`lib/tend.soil` / `lib/VERSION`. Load order is the canonical prelude,
`tools/devex/audio.soil`, `tools/devex/presentation.soil`, then
`lib/presentation.soil`. The package has no WIT/host/Spore dependency.

Tend currently parses/emits `(dependency ...)` but does not resolve dependency
members during `tend build`; there is no import/require grammar. The clean local
package test copies the package to a temp directory and supplies the lower-level
sources explicitly:

```sh
SOIL_WASM=/path/to/soil-wasm.wasm scripts/test-presentation-package.sh
```

Smallest Tend fix, using existing syntax only: expand path-dependency members
from the dependency's `tend.soil` and prepend them to build/test inputs. No new
registry or fake installer is used.

## Live oscillator v1.0.0

`live-oscillator-v1.ipynb` is the first live-computation proof: the canonical
running Soil kernel generates 64-sample parameterized oscillators, computes a
bounded radix-2 FFT in Soil, and derives scope/spectrum/table/audio from those
samples. A/B use changed frequency/sample-rate/amplitude; C redefines `dsp/gain`
in the same kernel and re-evaluates to prove state persistence. A GPU cell
changes shader/size/parameter and attempts the existing `wasi:webgpu` host call;
the canonical runner returns the actual grant denial, not a fabricated render.
Live copy: `soil-live-oscillator-1209.ipynb`.

## Presentation-only GPU/audio readback labs

`soil-gpu-lab-v1.ipynb` and `soil-audio-lab-v1.ipynb` are **presentation-only
readback** demos: they read previously produced worker artifacts/VFS frames and
do not provide live computation. They are retained and explicitly labeled; the
live oscillator is the current live proof.

## GPU lab readback v1.0.0

`soil-gpu-lab-v1.ipynb` reads the actual `soil-webgpu` host-dispatched PNG,
the external wgpu Mandelbrot PNG, and the native execution metrics JSON from
authorized VFS. The markdown/table distinguish Soil-dispatched host execution,
standalone external wgpu execution, and the UMIE CUDA `343.093 us` p50
benchmark. Notebook cells perform canonical host VFS readback; they do not
re-render on the GPU. Live copy: `soil-gpu-lab-1209.ipynb`.

## Audio lab v1.0.0

`soil-audio-lab-v1.ipynb` reads the existing verified 0.6s/8000Hz deterministic
WAV and displays its actual first-20ms oscilloscope SVG and full-record FFT SVG.
Waveform/FFT/metrics were generated from exact WAV samples by a bounded host
analysis; the Soil cells use `presentation:audio`, `presentation:image`, and
`presentation:table` plus VFS artifact verification. No Python cells. Live copy:
`soil-audio-lab-1209.ipynb`.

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
