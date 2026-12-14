# Soil provider image: persistent canonical core/image execution

Date: 2026-12-13  
Task: `soil-smyx`  
Source base: `abdd3ee` (`feat/journals-transmog-provider-1213`)  
Loam source commit: `a0855be` (`feat/soil-smyx-image-eval`, local)

## What was wrong

The P0 audit in `journals-soil-provider-p0-1213.md` was exact:

- `loamd image eval` on the native store is a closed live-image vocabulary.
- The managed external image used a wasmtime `soil-wasm` host with WASI only,
  so it could not link `fpl:engineering/native`.
- `loam run` read stdin to EOF, so
  `loamd -> adapter -> loam run soil-engineering` could never answer the first
  JSON request.

The first two are solved by using the already-installed typed WIT command
`soil-engineering` as the image command. It evaluates `core/image.soil` plus
`tools/image/main.soil`, imports `fpl:engineering/native@0.1.0`, and reaches the
native sidecar through normal Loam plugin composition and
`loam:plugin/ipc@0.1.0`. No second evaluator is added.

The third was the actual transport contract. An external image runtime is a
long-lived JSON-line process. Loam's one-shot runner is not that process.

## Implementation

Loam `a0855be`:

- `loam run --stream` keeps the normal registry, grants, provider composition
  and one Store, but connects WASI stdin/stdout/stderr to the caller's
  descriptors.
- Streaming mode has no whole-command epoch deadline; the guest or image
  supervisor owns request deadlines.
- The one-shot `loam run` path is unchanged.

Soil:

- `scripts/loam-image-command-runtime` is the external runtime transport. It
  selects an installed command and executes `loam run --stream`. It does not
  parse JSON, evaluate Soil, or call a provider.
- `core/image.soil` and `tools/image/main.soil` accept `op: start` as the
  canonical attach operation used by `loamd`; this removes the previous Python
  adapter's protocol translation.
- `spores/engineering-soil` was rebuilt from its source so the committed
  `module.wasm` contains that canonical image server.
- The Python transport and Python engineering gallery kernels added in
  `972154f` were removed.

`tests/fixtures/engineering-image` is a command-entrypoint image Spore used to
start an isolated external runtime. It grants nothing itself; the command's own
`command.toml` requires `fpl:engineering/native@0.1.0`, and Loam links only that
provider through the isolated provider root.

## Actual trace

Trace: `artifacts/journals-soil-provider-image-1213/soil-provider-image-trace.log`

Run command:

```sh
LOAM_BIN=/home/ajmwagar/loam-live-activation/target/release/loam \
LOAMD_BIN=/home/ajmwagar/loam-live-activation/target/release/loamd \
  scripts/test-soil-provider-image.sh
```

Result:

```text
soil provider image ok: persistent state, geometry/DFM, FK/IK, articulation, explicit error
soil provider image regression ok
```

The same isolated image, without restarting it between cells:

```text
(defun cell-state () 41)                       -> nil
(+ (cell-state) 1)                             -> 42
(engineering/stackup 10.77 10.16 82.55 "m")    -> ISO 2768-m, assembles false, margin -0.39
(engineering/stackup 10.77 10.16 82.55 "nope") -> explicit invalid host error
(+ (cell-state) 2)                             -> 43
(engineering/fk 1000 600 0.7 -1.1)             -> black_book pose x=1317.4787836862197
(engineering/ik ... (field p :pose) ...)       -> converged true, 4 iterations, err 7.67e-7
(engineering/articulation ... 4)               -> 4 samples
(engineering/geometry <enclosure-coupon.ron>)  -> volume 34622.364526613404, DFM blocked
(+ (cell-state) 1)                             -> 42
```

The state line after the provider error is the last-good check at the image
level: a failed provider call does not discard definitions already evaluated in
the live Store.

## Regression

`scripts/test-soil-provider-image.sh` starts an isolated `loamd` socket, uses
the real runtime script, evaluates multiple sequential cells, asserts retained
state, calls Transmog geometry/DFM and black_book FK/IK/articulation, asserts an
explicit provider error, and asserts state survives the error. It does not use a
Python evaluator or call the sidecar directly.

`cargo test -p loam --lib command::tests` passes (12 tests) on the Loam commit.

## Exact remaining blockers

No production or managed-image claim is made.

1. Loam `a0855be` is a local commit. It is not pushed or released, and the
   installed `/usr/local/bin/loam` and `/home/ajmwagar/.local/bin/loamd` were
   not replaced. The isolated run used
   `/home/ajmwagar/loam-live-activation/target/release/{loam,loamd}` built from
   that commit.
2. The native Loam store still cannot evaluate arbitrary Soil source. This
   work uses the external command runtime, not native source evaluation. The
   native store remains the closed `(inspect)/(call)/(patch ...)` vocabulary.
3. The command runner has no filesystem preopen. The image can evaluate Soil
   and call the provider, but `fs/read` of a host path returns `No such file or
   directory`. Geometry verification passed the RON inline. Tend context files
   and notebook-adjacent design files therefore need either inline source, a
   granted `soil:vfs` provider, or a separate preopen owner change.
4. This shell has no `ipykernel`, so the Jupyter reattach/last-good/Tend
   pinning tests could not be executed here. They are not claimed as verified
   for this image. The image-level retained state and explicit error path were
   verified.
5. No broad restart and no managed image/root was modified. The test used an
   isolated socket, isolated command root, and the source provider root.
