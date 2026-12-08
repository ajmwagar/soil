# Soil Jupyter kernel

An optional Jupyter kernel that drives Soil's existing persistent native REPL.
The Python process is only a transport adapter: it starts one `soil repl`
process per kernel and sends each cell to it. There is no Python-side Soil
evaluator and no second REPL.

Status: first vertical slice, 2026-12-07. It does not add a VFS path, a new
evaluator, or a new presentation protocol.

## Prerequisites

- The native Soil toolchain with a working `soil repl` command.
- Python 3.9 or newer and Jupyter (or JupyterLab).
- For an image result: an explicitly authorized local image asset.

If you are testing from a Soil source checkout instead of an installed
toolchain, build `soil-wasm.wasm` from the pinned `soil-rust` bootstrap and use
`scripts/test-jupyter.sh` as the example launcher. The test sets
`SOIL_JUPYTER_REPL` to that launcher.

## Install

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e integrations/jupyter
soil-jupyter-install --user
jupyter kernelspec list        # should include soil
```

`--prefix DIR` installs under `DIR/share/jupyter` instead of the per-user data
directory.

Open the example:

```sh
jupyter lab integrations/jupyter/examples/soil-dev.ipynb
```

## Configuration

| Variable | Meaning |
|---|---|
| `SOIL_JUPYTER_REPL` | Full command used to start the REPL. Default: `soil repl`. The value is split with shell-like quoting; it is not run through a shell. |
| `SOIL` | Soil executable used when `SOIL_JUPYTER_REPL` is unset. |
| `SOIL_JUPYTER_PRELOAD` | Optional `os.pathsep`-separated Soil source files. Each top-level form is sent to the persistent REPL at startup, in order. |
| `SOIL_JUPYTER_ASSET` | Optional path to one local image asset. A presentation descriptor is rendered only when its SHA-256, byte length, and magic match this file. |

Example image setup:

```sh
export SOIL_JUPYTER_PRELOAD="$PWD/std/wasi/stdio.soil:$PWD/tools/devex/presentation.soil"
export SOIL_JUPYTER_ASSET="$PWD/site/og.png"
```

Then the notebook can evaluate an existing `presentation/image-result` form and
receive both `text/plain` and `image/png`. The descriptor never carries bytes,
URLs, or paths; the adapter refuses an asset whose digest, size, or MIME does not
match.

## Test

The test installs a temporary kernelspec, starts a real kernel with
`jupyter_client`, and checks cross-cell state, plain text, an evaluation error,
recovery, and an image MIME result:

```sh
SOIL_WASMTIME=/path/to/wasmtime \
SOIL_WASM=/path/to/soil-wasm.wasm \
PYTHON=.venv/bin/python \
scripts/test-jupyter.sh
```

For a normal installed toolchain:

```sh
SOIL_WASMTIME=wasmtime \
SOIL_WASM="$HOME/.local/share/soil/current/bin/soil-wasm.wasm" \
PYTHON=.venv/bin/python \
scripts/test-jupyter.sh
```

The test requires the `jupyter_client` package; install the package's
dependencies first.

## Bounds and current limitations

- One persistent REPL process per kernel. Normal cells share definitions.
- The existing native REPL terminates on an evaluation error. The kernel
  reports the error and starts a fresh REPL, so definitions are reset after an
  error. This is a property of the current native REPL, not a hidden retry or
  second evaluator.
- Cell source is collapsed to complete top-level forms for the line-oriented
  REPL. Literal newlines inside strings are rejected.
- No stdin, streaming output, completion, inspection, or arbitrary file access.
- No VFS access. An image is rendered only from the one local asset named by
  `SOIL_JUPYTER_ASSET`.
- The adapter does not promote or deploy the experimental Soil release.
