# SymEngine symbolic math plugin

This is a bounded, locally installed prototype of a native C++ scientific
capability behind the existing Loam plugin model. It is **not** a second runtime
and it does not require rebuilding Loam for ordinary consumption.

## Actual pattern inspected

- **Elmers** packages its UI half as a Spore (`spore.toml` + `module.wasm` +
  Lua view) and its workflow runner as a `wasi:http` Soil Spore. It does not
  need a second native engine for the package boundary.
- **Loam** treats a plugin as a Spore that exports non-WASI WIT. A
  `[plugin] sidecar = "bin/..."` package is a *native-sidecar* plugin: the Wasm
  adapter exports the typed interface and imports `loam:plugin/ipc@0.1.0`; Loam
  owns the sidecar process and line-delimited JSON IPC.
- **Tend/Spore** install is the same `loam install` path as any Spore. The lock
  covers `module.wasm`, the package-relative sidecar and WIT. No separate plugin
  root or package format exists.
- **Bob** is the build placement/cache plane; this prototype uses a local
  bounded scratch build so it does not depend on a fleet builder or the Mac.
- Existing math in Soil is the bounded `audio`/DSP and `lib/mu.soil` helper
  layer. There was no general CAS provider in the expression path.

## Files

```text
spore.toml                 exported fpl:symbolic/math@0.1.0 + sidecar
wit/symbolic.wit           typed exact/approximate contract and limits
adapter/                   Wasm adapter: WIT -> loam:plugin/ipc
consumer/                  small `symbolic` command consumer for REPL and tests
sidecar/symengine_host.cpp C++ SymEngine implementation
build.sh                   pinned source build + wasm adapter + native sidecar
signatures/local.asc        explicit local development seal (not a publisher key)
```

## Build and install

```sh
./spores/symengine-math/build.sh
ROOT="$PWD/.scratch/symengine"
loam install "$PWD/spores/symengine-math" --root "$ROOT/spores" --allow-unsigned-dev
loam install "$PWD/spores/symengine-math/consumer" \
  --root "$ROOT/commands" --provider-root "$ROOT/spores" --allow-unsigned-dev
loam run --root "$ROOT/commands" --root "$ROOT/spores" symbolic derivative "x^3 - 3*x + 1" x
```

SymEngine is cloned from the MIT-licensed upstream and pinned at
`76304e269d789d45e0cfcf51f954198586ef3058`. It is built with GMP into a bounded
scratch prefix; nothing is installed system-wide. The adapter and consumer are
Rust `wasm32-wasip2` components using `wit-bindgen`.

## Contract and limits

`fpl:symbolic/math@0.1.0` exposes:

- `derivative(expression, variable, limits)` → exact symbolic outcome
- `simplify(expression, limits)` → exact symbolic outcome
- `substitute(expression, variable, replacement, limits)` → exact symbolic outcome
- `evaluate(expression, assignments, limits)` → approximate numeric outcome
- `sample(expression, variable, start, end, count, limits)` → approximate points

Exact outcomes also carry the SymEngine printer's LaTeX. The Journal renders it as
native MathJax with a `text/plain` fallback after rejecting active TeX/HTML
commands; the notebook never sees provider JSON or IPC.

The sidecar enforces expression/result byte caps, a term cap, a bounded sample
count, finite numeric results, and a hard preemptive timeout. Each request runs
in a disposable forked worker with RLIMIT_CPU/AS/FSIZE bounds; the supervisor
kills a stalled worker at the request deadline, returns a typed timeout, and
serves the next request normally. The Journal kernel does not die with the
worker and never replays the failed call. The WIT error enum carries `timeout`.

## Provenance

The package is unsigned except for the explicit local development seal; it is
installed with `--allow-unsigned-dev` in an isolated root. Package and lock
digests are recorded in the receipt under
`/home/ajmwagar/artifacts/journals-reattach-symbolic-1211/`. This is a prototype,
not a production publisher trust decision.
