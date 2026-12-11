# Portable Soil kernel artifact

A versioned, self-contained kernelspec bundle for the canonical Soil kernel and
rich presentation. The artifact contains:

```text
launch.py, canonical_kernel.py, kernel.json
share/soil-canonical/        pinned canonical modules and prelude
share/soil-wasm.wasm         pinned runner
bin/wasmtime-<platform>      platform-specific wasmtime
examples/soil-media-immediate.ipynb
requirements.lock             pinned dependency set
MANIFEST.json                 commits, hashes, version, platform
install.py                    explicit installer interface
smoke.py                      fresh-install KernelManager smoke test
```

No ambient checkout, kernelspec home, `SOIL_*` variable, or wasmtime on `PATH`
is required. `launch.py` resolves the bundled platform tag and falls back only
if an owner explicitly overrides `SOIL_WASMTIME`.

## Build

```sh
python3 integrations/jupyter/portable/build.py --version 0.4.0
```

Build on each target platform with that platform's wasmtime. See
`adapters/README.md`.

## Install

```sh
python3 install.py \
  --kernelspec-dir /srv/jupyter/share/jupyter/kernels/soil \
  --python /srv/jupyter/venv/bin/python
```

Or use `--prefix /srv/jupyter --python ... --name soil`. The installer preserves
existing kernel files as a timestamped backup before replacement and copies the
entire self-contained artifact.

## Smoke test

```sh
/srv/jupyter/venv/bin/python install.py ... # install first
/srv/jupyter/venv/bin/python smoke.py \
  --jupyter-path /srv/jupyter/share/jupyter
```

The smoke test supplies a minimal kernel environment and checks text, table,
SVG plot, and inline WAV audio bytes/controls. It does not use Loam, MCP, or VFS.

## Optional capabilities

The portable artifact intentionally excludes the Loam image kernels and
`soil-repl` MCP provider. Those remain separate capability-gated integrations
until their ACL and session proofs are promoted by the owner. The multimedia
notebook is immediate and requires only the bundled canonical source/wasm.
