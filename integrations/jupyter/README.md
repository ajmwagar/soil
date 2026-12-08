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

## Soil syntax highlighting (first increment)

JupyterLab 4.6.7 uses CodeMirror 6. The canonical kernel now advertises:

```json
"language_info": {
  "name": "soil",
  "mimetype": "text/x-soil",
  "file_extension": ".soil",
  "codemirror_mode": {"name": "Common Lisp", "mime": "text/x-common-lisp"}
}
```

That maps Soil cells to JupyterLab's built-in Lisp/Common Lisp mode, not Python.
It colors comments, strings, numbers, `def*`/`cond`/`let`/`if`/`defmacro`
keywords, symbols, and delimiters. This is metadata-only; it does not add a
Python Soil parser, a second kernel, or a new runtime.

The reproducible app-owner recipe is:

```sh
python3 integrations/jupyter/install_highlight.py \
  --kernelspec-dir /path/to/jupyter/share/jupyter/kernels/soil
```

It backs up the bridge, copies the current canonical bridge, and leaves the
kernelspec `argv`/`env`/display name and every other `kernel.json` field
untouched. JupyterLab 4 takes `language_info` from the live kernel_info reply,
which is where `codemirror_mode` is advertised. Existing running kernels keep
their old `language_info` until restarted; new kernels/notebooks get the colored
cells on the next browser load.

## Existing Loam live-image attach

`loam_image_kernel.py` is a separate per-image Jupyter kernel. It does not
evaluate Soil or start a second runtime: each cell is sent to the existing
`loamd image eval` closed vocabulary for one named, already-running Loam image,
using that image context's principal and scopes.

A kernelspec is bound to one image or to a declarative image name by environment:

```text
# existing image
LOAM_IMAGE_ID, LOAM_IMAGE_ACTOR, LOAM_IMAGE_CONTEXT, LOAM_IMAGE_SOCKET,
LOAMD_BIN, LOAM_IMAGE_DESKTOP, LOAM_IMAGE_ALLOW_MUTATION

# named acquire/attach-or-create
LOAM_IMAGE_NAME, LOAM_IMAGE_SPORE, LOAM_IMAGE_POLICY=persistent,
LOAM_IMAGE_CREATE=1, LOAM_IMAGE_PROJECT
```

`loam_named_images.py` resolves the name within Desktop/project/execution scope
to one image id, takes a per-id file lock, then uses the existing
`loamd image plan/status/start/eval/stop` lifecycle. It owns no registry. Handles
are local: detach/close never stops the shared image. Only `persistent` is real
for the external core/image runtime; idle/scoped/fork are refused. Reset is a
destructive `stop`+`start`, not a fake generation: it requires
`LOAM_IMAGE_ALLOW_RESET=1`, `LOAM_IMAGE_RESET_GRANT`, the current
`started_ms:pid` epoch, and `confirm=True`. Stale handles reject with
`LoamImageStale`; `(loam/image reattach)` explicitly reacquires.

Existing Desktop/worktree images are bind-only. Set `LOAM_IMAGE_BIND_EXISTING=1`
with `LOAM_IMAGE_ID`, `LOAM_IMAGE_CONTEXT`, and optional
`LOAM_IMAGE_LINK_PROJECT`; the kernel reads the existing DevEx VFS link, validates
that it names the same image and does not grant access, and binds without
start/stop/registration. Native `inspect`/`call`/bounded `patch` show the actual
generation. A patch is sent with the handle's expected generation and the handle
refreshes only after success; a stale expected generation is rejected by the
runtime `image generation CAS`. This is still not arbitrary Soil eval.

Control cells use the small host-side translation over canonical ops:

```text
(loam/image status)
(loam/image load "/absolute/root/file.soil")
(loam/image checkpoint "/absolute/root/checkpoint.soil")
(loam/image restore "/absolute/root/checkpoint.soil")
(loam/image reload)
(loam/image detach)
(loam/image reattach)
```

Checkpoint uses the canonical loaded-source snapshot; `restore` re-loads the
recorded paths. The in-memory image reports reload as unimplemented, and fork
is not exposed. See `journals/LoamSession.ipynb` for the folded declaration and
visible live status.

Install per-image kernelspecs from the owner policy with:

```sh
python3 integrations/jupyter/install_loam_image.py \
  --policy /path/to/image-picker-policy.json \
  --kernelspec-root /path/to/share/jupyter/kernels \
  --desktop fpl \
  --actor avery@fpl.dev \
  --socket /path/to/loamd.sock \
  --loamd /path/to/loamd
```

The installer reads the existing Loam image status; it never starts, stops, or
registers an image. Production images are refused unless the policy explicitly
allows production and the owner passes `--allow-prod`. Installed kernels default
to `LOAM_IMAGE_ALLOW_MUTATION=0`; mutation commands (`patch`, `clear`,
`activate`, `rollback`, `replace`) are rejected by the kernel. Kernel interrupt
and shutdown are no-ops at the image layer, so restarting a Jupyter kernel never
stops or mutates the shared image.

For the disposable live test daemon:

```sh
LOAM_IMAGE_LIVE_TEST=1 LOAM_IMAGE_ID=dev LOAM_IMAGE_ACTOR=avery@fpl.dev \
LOAM_IMAGE_SOCKET=/tmp/image-picker-tests/loamd.sock LOAMD_BIN=/tmp/loamd-live \
/tmp/soil-jupyter-venv/bin/python -m unittest \
  integrations.jupyter.tests.test_loam_image_live -v

LOAM_IMAGE_ISOLATION_TEST=1 \
LOAM_IMAGE_SOCKET=/tmp/image-picker-tests/loamd.sock \
LOAM_IMAGE_SPORE=/tmp/image-picker-tests/marbles-live \
LOAM_IMAGE_ACTOR=avery@fpl.dev LOAMD_BIN=/tmp/loamd-live \
/tmp/soil-jupyter-venv/bin/python -m unittest \
  integrations.jupyter.tests.test_loam_image_isolation -v
```

The live isolation test starts disposable `iso-a`/`iso-b`, patches only
`iso-a`, verifies `iso-a probe=7` and `iso-b probe=0`, checks a wrong actor is
denied, and stops only those two test images.

## Soil REPL MCP provider

`soil_repl_mcp_provider.py` + `soil-repl.provider.json` are a bounded
`mycelium.mcp.provider.v1` deployment provider for the same canonical
`loamd image eval` boundary used by the Jupyter image kernels. Operations:

```text
images  attach  sessions  inspect  eval  detach
```

`attach` selects only an image authorized by the existing owner policy and
creates a subject-owned provider session lease with TTL. `inspect`/`eval` accept
only `(inspect)`, `(call)`, or `(patch record-count N)`; arbitrary Soil source,
paths, shell, URLs, and credentials are refused. Results carry the typed
`repl-result` shape (`text/plain`, `application/json`, JSON presentation).
Provider sessions do not start/stop images and reject cross-image, wrong-subject,
expired, or production-default requests.

The Jupyter image kernel and this provider both call `loamd image eval`, so a
handler patch made through MCP is visible to the already-running Jupyter kernel
without restart, and a second disposable image remains unchanged. Notebook JSON
manipulation is not reimplemented here: the existing Jupyter MCP provider owns
revision-checked notebook edits and VFS snapshots.

## Owner onboarding

Owner-specific kernel/image bindings are installed by `install_owner.py` and
`owner_launch.py`; each owner gets a private VFS root, content store, HOME, XDG
directories, and explicit env. See [OWNER-ONBOARDING.md](OWNER-ONBOARDING.md).
The shared `fpl` VFS root is refused, and the kernelspec env contains only a
mode-0600 owner config path. This is the CLI replacement for the deferred ACL UI.

## Optional GPU canvas demo

`examples/soil-gpu-canvas-demo.sh` runs the existing `soil-webgpu` host with a
pinned `wasi:webgpu@0.3.0-rc.2` component, converts its BGR24 frame to PNG, and
publishes it to the owner VFS. `examples/soil-gpu-canvas.ipynb` then consumes
that artifact through `presentation/artifact-result` and shows provenance as
typed table/JSON results. It is capability-gated and is not part of the portable
kernel artifact; it does not add a second GPU API or a Python evaluator.

The current source host still needs a rebuild before it accepts the current
fixture; the demo pins a host/fixture pair that actually runs. UMIE inference is
not claimed: `ai.myc/v1/models` returns 401 and no UMIE service is present.

## Shared rich results

The canonical `repl-result` contract is preserved end to end. A cell may return
`presentation/json-result`, `table-result`, `svg-result`, `image-result`, or
`artifact-result`; the kernel maps the optional `:presentation` descriptor to a
safe Jupyter MIME bundle while keeping `text/plain` as the fallback.

| Kind | Jupyter MIME | Host check |
|---|---|---|
| text/plain | `text/plain` | native text fallback |
| JSON | `application/json` | parsed JSON, no raw HTML |
| table | `text/html` | cells escaped, table shape validated in Soil |
| SVG | `image/svg+xml` | passive SVG only; scripts/events/external refs rejected |
| audio | `audio/wav` + safe `<audio controls>` | RIFF/WAVE/PCM, rate/channels/bits/data-size checks |
| image | `image/png` etc. | explicit `SOIL_JUPYTER_ASSET` or VFS path, sha256/length/sniff check |
| VFS artifact | safe image/JSON/text/audio | `fungos-vfs get` through an owner root, then sha256/length/MIME check |

`examples/soil-media-demo.ipynb` and `examples/terminal-repl-demo.sh` prove
the generated sine WAV, Soil-calculated SVG plot/table, inline audio, and
desktop-VFS audio artifact. The WAV bytes, header, base64, plot points, and
table rows are calculated in `tools/devex/audio.soil`; the host only marshal
the verified bytes and safe controls.

VFS artifact reads use:

```sh
SOIL_JUPYTER_VFS_ROOT=/owner/authorized/vfs
SOIL_JUPYTER_VFS_BIN=/path/to/fungos-vfs
```

The VFS root/ACL is the host boundary; the bridge never accepts a URL, absolute
path, or unverified MIME. A failed artifact check silently falls back to the
canonical text result. Highlighting is metadata-only and does not depend on any
rich-output descriptor.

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
lib/presentation.soil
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
