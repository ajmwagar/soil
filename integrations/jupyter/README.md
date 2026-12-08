# Optional Jupyter kernel for Soil

The primary kernel is a bridge to the canonical Soil typed execution boundary.
`kernel.json` launches `canonical_launch.py` / `canonical_kernel.py`, which start
the canonical DevEx stdio server (`tools/devex/main.soil`) from the canonical
source worktree. It does not parse or evaluate Soil in Python.

Each Jupyter cell becomes one correlated native request:

```text
(request ID execute "<cell source>" [STEPS])
```

The canonical server runs `core/repl.soil` -> `try-load`. That single boundary
uses the native reader for multiline forms, strings, comments, and multiple
forms. Success is a typed `repl-result` including `nil`; failure is a typed
`condition` (`load-error`, `eval-error`, or `execution-error`) with the native
message. A failed load is atomic, so the persistent image recovers for the next
cell. The request ID is the correlation key; there is no completion marker and
no Python-side Soil reader.

The provisional marker adapter remains available as a fallback:
`kernel-fallback.json` launches `launch.py` / `soil_kernel.py`. It is kept only
for comparison and rollback; its 17 tests still run.

## Install

```sh
pip install ipykernel jupyter-client
jupyter kernelspec install --user integrations/jupyter --name soil
jupyter kernelspec list
```

For the fallback while diagnosing the canonical runner:

```sh
mkdir -p /tmp/soil-fallback
cp integrations/jupyter/kernel-fallback.json /tmp/soil-fallback/kernel.json
cp integrations/jupyter/launch.py integrations/jupyter/soil_kernel.py /tmp/soil-fallback/
jupyter kernelspec install --user /tmp/soil-fallback --name soil-fallback
```

## Canonical configuration

| Variable | Meaning |
|---|---|
| `SOIL_CANONICAL_ROOT` | Canonical Soil source worktree. Default `~/work/jupyter-soil-501257e2`. |
| `SOIL_WASM` | Prebuilt canonical runner. Default `~/src/soil-rust-pilot/target/wasm32-wasip2/release/soil-wasm.wasm`. |
| `SOIL_WASMTIME` | `wasmtime` executable. Default `wasmtime` on `PATH`, then `~/.local/opt/wasmtime-v48/wasmtime`. |
| `SOIL_JUPYTER_STEPS` | Optional evaluator step budget passed to `try-load`. |
| `SOIL_JUPYTER_TIMEOUT` | Response timeout in seconds. Default `60`. |

The canonical source modules loaded by the bridge are:

```text
core/prelude.soil
std/bindings/wasi-io.generated.soil
std/bindings/wasi-cli.generated.soil
std/wasi/stdio.soil
core/repl.soil
tools/lsp/protocol.soil
tools/lsp/document.soil
tools/lsp/analyze.soil
tools/devex/presentation.soil
tools/devex/condition.soil
tools/devex/inspector.soil
tools/devex/protocol.soil
tools/devex/main.soil
```

`kernel.json` uses `{resource_dir}` so the installed kernelspec works from any
cwd. The launcher pins `sys.path` to its own directory.

## Fallback configuration

The fallback uses a line-oriented native `soil-repl` and `SOIL_REPL` /
`SOIL_ROOT` / `SOIL_KERNEL_TIMEOUT`. See the previous adapter notes in
`soil_kernel.py`. It is not the canonical path.

## Tests

The canonical tests need `jupyter_client`, `wasmtime`, the canonical source
worktree, and `soil-wasm.wasm`:

```sh
SOIL_CANONICAL_ROOT=$HOME/work/jupyter-soil-501257e2 \
SOIL_WASM=$HOME/src/soil-rust-pilot/target/wasm32-wasip2/release/soil-wasm.wasm \
SOIL_WASMTIME=$HOME/.local/opt/wasmtime-v48/wasmtime \
/tmp/soil-jupyter-venv/bin/python -m unittest discover \
  -s integrations/jupyter/tests -v
```

Current suite: 25 tests (8 canonical + 17 fallback), covering persistent
`defun`, nil typed results, multiline/comment/string/multiple-form reader,
typed error recovery, interrupt/restart, and real `KernelManager` execution.

## Known limits

The canonical server is synchronous. `interrupt` restarts the child process, so
the image is fresh after a cancel. Host-side blocking calls are still not
cancellable inside the evaluator; the step budget and process restart are the
available bounds.
