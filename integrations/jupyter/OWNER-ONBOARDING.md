# Jupyter owner onboarding — least-privilege kernel/image bindings

This is the CLI onboarding path for owners such as `jw` and `jm`. It replaces
the deferred ACL UI with an explicit, auditable installer. It does not start,
stop, patch, or copy Loam images, and it does not use the shared `fpl` VFS root.

## What each owner gets

```text
<base>/<owner>/
  cas/          owner-only fungos-vfs content store
  vfs/          owner-only VFS root
  home/         kernel HOME
  tmp/          kernel TMPDIR
  xdg-*/        owner-only XDG config/data/cache
  config/       mode-0600 launcher configs
  kernels/
    soil-<owner>                  canonical Soil kernel
    loam-<owner>-<image>           optional image-bound kernel
  owner.json    installation/security receipt
```

The kernelspec env contains only `SOIL_OWNER_CONFIG=<mode-0600 path>`.
`owner_launch.py` reads that config, validates it, replaces the inherited
environment, and `execve`s the existing canonical or Loam launcher. Ambient
server credentials therefore do not reach the kernel. Each owner also gets a
private `FUNGOS_VFS_CAS`; VFS content is not shared through the machine CAS.

## Install JW and JM

Use the real canonical root, wasm, wasmtime, VFS binary, and Python that already
run the preview kernels:

```sh
PY=/home/ajmwagar/swiss-watch/jupyter-preview/venv/bin/python
BASE=/home/ajmwagar/.local/share/soil-jupyter/owners

"$PY" integrations/jupyter/install_owner.py \
  --owner jw --base "$BASE" \
  --canonical-root /home/ajmwagar/work/jupyter-soil-501257e2 \
  --wasm /home/ajmwagar/src/soil-rust-pilot/target/wasm32-wasip2/release/soil-wasm.wasm \
  --wasmtime /home/ajmwagar/.local/opt/wasmtime-v48/wasmtime \
  --vfs-bin /home/ajmwagar/.local/bin/fungos-vfs \
  --python "$PY" \
  --image-id owner-jw --image-actor jw@fpl.dev --image-context jw \
  --image-socket /tmp/image-picker-tests/loamd.sock --loamd /tmp/loamd-live

"$PY" integrations/jupyter/install_owner.py \
  --owner jm --base "$BASE" \
  --canonical-root /home/ajmwagar/work/jupyter-soil-501257e2 \
  --wasm /home/ajmwagar/src/soil-rust-pilot/target/wasm32-wasip2/release/soil-wasm.wasm \
  --wasmtime /home/ajmwagar/.local/opt/wasmtime-v48/wasmtime \
  --vfs-bin /home/ajmwagar/.local/bin/fungos-vfs \
  --python "$PY" \
  --image-id owner-jm --image-actor jm@fpl.dev --image-context jm \
  --image-socket /tmp/image-picker-tests/loamd.sock --loamd /tmp/loamd-live
```

`--image-*` is optional. When supplied, the installer reads live image status
and refuses unless the image principal matches the owner actor and the image
has `inspect` and `call` scopes. It writes `LOAM_IMAGE_ALLOW_MUTATION=0`, never
copies records, and refuses production attach unless `--allow-prod` is
explicitly passed.

The owner kernel roots are visible to Jupyter by adding the owner root to that
owner server's `JUPYTER_PATH`, e.g.:

```sh
JUPYTER_PATH=/home/ajmwagar/.local/share/soil-jupyter/owners/jw
```

For a shared Jupyter server, the installer owner should publish only the
owner’s kernelspec into the owner’s server namespace; do not merge both owner
kernel directories into one unauthenticated namespace.

## Audio and GPU demos

The existing canonical notebooks remain runnable:

- `examples/soil-media-demo.ipynb`: audio/WAV, SVG, table.
- `examples/soil-gpu-canvas.ipynb`: real `soil-webgpu` PNG artifact.

Artifacts must be in the owner VFS root and owner CAS. Render the GPU artifact
with the existing host/fixture and owner root, then put the canonical audio/logo
fixtures into the same owner VFS (copying bytes is fine; never point the kernel
at the shared `fpl` root):

```sh
OWNER=jw
ROOT=/home/ajmwagar/.local/share/soil-jupyter/owners/$OWNER
export FUNGOS_VFS_CAS="$ROOT/cas"
export SOIL_JUPYTER_VFS_ROOT="$ROOT/vfs"

SOL_WEBGPU=/home/ajmwagar/soil-workspace-target/debug/soil-webgpu \
SOIL_WEBGPU_FIXTURE=/home/ajmwagar/artifacts/soil-gpu-canvas-1209/wgpu-canvas-pinned.wasm \
SOIL_GPU_OUT="$ROOT/gpu" SOIL_GPU_SIZE=480x640 \
FUNGOS_VFS=/home/ajmwagar/.local/bin/fungos-vfs \
integrations/jupyter/examples/soil-gpu-canvas-demo.sh
```

Then run the existing notebooks with kernel `soil-jw` / `soil-jm`. The canonical
kernel verifies the artifact SHA-256, byte length, and MIME before rendering.

## Verification

```sh
# launcher/config/image isolation tests
python -m unittest integrations.jupyter.tests.test_owner_onboarding -v

# actual kernel smoke (clean kernel env)
JUPYTER_PATH="$BASE/jw" python integrations/jupyter/examples/run_notebook_smoke.py \
  --jupyter-path "$BASE/jw" --clean-env

# owner evidence: typed execution, audio, GPU artifact, VFS cross-read,
# image isolation and credential stripping
```

Evidence from the JW/JM onboarding run is recorded in
`/home/ajmwagar/artifacts/soil-owner-onboarding-1209/`.

## Security boundary

The current preview server runs kernels as one Unix account. This onboarding
provides least-privilege **kernel bindings**, private VFS/CAS roots, explicit
env, and Loam actor/image checks. It is not an OS-user sandbox. Full multi-tenant
isolation still requires per-owner Jupyter servers and/or Unix users; the ACL UI
remains deferred.
