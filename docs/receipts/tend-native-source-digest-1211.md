# Tend native source digest — 2026-12-11

Task: `tend-native-source-digest-1211` (parent `journals-tend-package-context`,
project `soil`, priority P0).
Lane: generic Tend package/digest/lock path. No notebook, kernel, service, or
global install changes.

## Revision

```text
repo      /home/ajmwagar/src/fungOS/soil
worktree  /home/ajmwagar/work/tend-native-source-digest-1211
branch    feat/tend-native-source-digest-1211
base      feat/tend-package-context-1211  7b411df
code      b03ca2abf778316743dedd4cba1324fecf22217d
commit    ca5f75b/864b745 receipts, amended here

runtime checkout  /home/ajmwagar/work/soil-rust-native-digest-1211
runtime branch    feat/native-byte-digest-1211
runtime base      5bbce90
runtime commit    4881becdaa9542e970df7b8280d83d754fc3e3f6
soil-wasm sha256  f3ef98c50eacacfee7f0d4fbfd39ed012f1de438048bd15277c6c3c1d626db2c
```

Toolchain: `wasmtime 48.0.11`, `rustc 1.98.1`, target `wasm32-wasip2`.
The runtime was built only into the isolated worktree target directory; no
shared/global binary was replaced and no service was restarted.

## What changed

Runtime (`soil-rust`):

- Added one host-free builtin, `(sha256-bytes value)`, returning lowercase
  SHA-256 hex over the UTF-8 bytes of a string or an explicit byte list.
- It is a pure computation, not a capability: no grant, host call, clock,
  network, or process. Unit tests cover the standard empty/`abc` vectors, the
  byte-list spelling, and a representative 1 MiB input.

Tend:

- `tools/tend/digest.soil` probes the native builtin once with `try-eval` and
  keeps the existing pure-Soil arithmetic SHA-256 as the portable fallback for
  older images. Both paths keep the `sha256:` lock identity.
- `tend.lock.v1` now records every transitive package (not only direct
  dependencies), every package source path/bytes/digest, every root source
  path/bytes/digest, and pinned git `url`/`rev` provenance.
- `tend lock --check` rejects stale manifests, missing root digest sections,
  missing sources, package/root digest mismatches, git provenance mismatches,
  and missing context sources. It is offline and does not require the git origin.
- Wildcard members now lock every matched file, not only the first.
- Relative package paths are normalized, so nested path dependencies resolve
  consistently. This exposed and fixed the stale `lib/tend.soil` path
  (`../tools/devex`, not `../../tools/devex`).
- The fixture root now has two members, so root member locking/tamper detection
  is exercised rather than assumed.
- `tend.context.soil` is now data-only (`tend.context.v1`) and calls one
  canonical loader, `tend/context-load`, with the lock path and expected lock
  digest. No generated raw `load`/`fs/read` statements remain.
- `tools/tend/context.soil` verifies the lock digest/schema, root manifest,
  every package/root source digest and byte count, rejects absolute paths and
  `..`, and loads only verified source strings. Missing `fs/read` or digest is
  a typed `capability` error; there is no unverified fallback.
- Previous eight fixture steps are preserved. Step 2 now checks loader `ok`,
  wrong lock digest, unsafe lock path, and the explicit missing-capability
  error. Step 5 tampers with every locked source and requires both
  `tend lock --check` and the runtime loader to reject it.

## Benchmark

Native builtin, Agora One, isolated worktree:

```text
canonical math -> Mu -> Present -> presentation-lower   36,696 bytes  103 ms
representative root source                            1,048,576 bytes  111 ms
```

Portable fallback on a legacy image (no `sha256-bytes` builtin):

```text
sha256("abc")   ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad
sha/native?     false
elapsed         2.612 s for one 64-byte block
```

This is the intended compatibility path only; the previous 16 KiB pure-Soil
lock took about 346 s. The legacy context loader also completed on the old
wasm with the pure-Soil fallback: a 300-byte lock plus 20-byte source took
14.1 s and loaded the expected definition.

## Acceptance

Fixture gate with the new runtime:

```sh
PATH=/home/ajmwagar/.local/opt/wasmtime-v48:$PATH \
SOIL_WASM=/home/ajmwagar/work/soil-rust-native-digest-1211/target/wasm32-wasip2/release/soil-wasm.wasm \
./scripts/test-tend-package.sh
```

```text
[1/8] lock + deterministic context
[2/8] same context imports and computes
[3/8] offline cached replay after removing the origin
[4/8] missing dependency is typed
[5/8] digest mismatch is typed for every locked source
[6/8] version/source update changes computation
[7/8] API reference is generated from real exports
[8/8] no copied package bodies
TEND-PACKAGE-OK clean=/tmp/tend-package.9UN6vC/app
lock=e62d78ae9d53f9428e0cb6b584d6975e0a40c144c0183bfcfd025a3c1ef2e307
```

Canonical package/digest gate:

```sh
PATH=/home/ajmwagar/.local/opt/wasmtime-v48:$PATH \
SOIL_WASM=/home/ajmwagar/work/soil-rust-native-digest-1211/target/wasm32-wasip2/release/soil-wasm.wasm \
./scripts/test-tend-native-digest.sh
```

```text
canonical sources=7 bytes=36696 (~36 KiB)
canonical-lock-ms=103 lock=9f682fbb2335286d45b84738859536b1bda0658816671ec92ae2e520b8cb0786
canonical-context answer=(6 4 3.5355339059327378 true)
tamper-sources=8
big-bytes=1048576 digest=sha256:37cb9feddde9135548ad1c4de7afb0a7b9e16e9b311b825181f88c2b96cf60ee
big-lock-ms=111
TEND-NATIVE-DIGEST-OK canonical-ms=103 big-ms=111
```

The canonical lock resolves four real packages:

```text
math@0.1.0
mu@0.3.0
presentation@0.3.0
presentation-lower        (existing lower manifest, unversioned)
```

The gate independently re-hashes every package and root source with Python
`hashlib.sha256`, checks byte counts, verifies a second lock is byte-identical,
runs `lock --check` with no cache/network, executes the canonical context, and
tampers with every locked source and the manifest. The 1 MiB source is
comments-only because lock correctness is about bytes, not compilation.

Core suite with the same runtime:

```text
200 passed, 0 failed, 0 skipped
```

This preserves the prior 198-test gate and adds the native/fallback
cross-check test.

## Source receipts

```text
96c0d9792e2850babe002e0d0240cd65d181fa4e2df8df23f22c3f4e666389fb  tools/tend/digest.soil
5a616572f6dad3f958de5d00a12234c6882c13e5ca4b30b37a3a609339ce0734  tools/tend/context.soil
77f12dce5f2d14bb3d9ab24474b79a66db69a62855bdcc9a33be410a6e5d9439  tools/tend/lock.soil
da0d4dc45802bc14a1a30ebc3480a0511e3553b57a74fe77f06ebe85c922e32d  lib/tend.soil
ab0d6472d0d9b2e8e63e8fd0155fc14a81bc3ddb11b4f558bcacbb3cae240987  tests/tend.soil
cb2a9b08692d83739d1cf3f8f3b19ef3804667271732e82ea92ad1c2719d6589  scripts/test-tend-package.sh
f0715f03c164fd4e95e61ac2c9c131b3939da2734b1a38609db3f1f7f6549d8a  scripts/test-tend-native-digest.sh
7ab46ec402b23d9cbd2f0190edc77ad164733fda71eb794ddf7562560ecc96bf  tests/fixtures/tend-package/app/src/app.soil
64dd51523d4a3d81dc04e9e42ca0f28596a9a664b25ca5bf14ced3ca7d83fb6f  tests/fixtures/tend-package/app/src/helper.soil
5aedb8426c4d3b22f8c3b63079d824dee55f15bac3bb9eface4035a46a6ca33f  docs/tend-package-context.md
868465726dcea9c7fd6f7974671dec5d4e87ed898cf9adb8d6b9d841c0832a14  tools/tend/README.md
5ef160bfa52845fb7387e1a021726316abe8cdd517fe731be0719b45335190b9  lib/README.md
3dff56948a7c21fa44342ab101731caede416dd2d9d08f30eeb5532e0e0f7714  lib/tests/presentation.soil
```

## Journals handoff

The Journals worker `pi:agora-one:9a7879f6-f7ea-4f79-a33a-50e1f3872eb8`
owns `lib/mu.soil`, `lib/math.soil`, integrations/jupyter, and the live
SignalLab/MathLab work. This lane did not edit those files.

Handoff contract:

1. Use the runtime above (or a later image containing `sha256-bytes`) and set
   `SOIL_WASM` to its explicit path; do not install or overwrite the shared
   binary.
2. Run `tend lock` in the Journals workspace. The new lock will record root
   members (`lib/mu.soil`, `lib/math.soil`) and all transitive packages. Existing
   locks that predate root/provenance fields fail closed with a typed stale-lock
   error; regenerate rather than hand-editing.
3. Add `tools/tend/digest.soil` and `tools/tend/context.soil` to the canonical
   module list before the context file, in both the REPL and Loam/Jupyter image
   runtime. The context file itself is now data-only and calls
   `(tend/context-load "tend.lock.json" "sha256:…")`; it contains no raw loads.
4. Fail closed on an `(err ((:kind …) (:message …)))` result from the context
   file. `tend context --check` remains the pre-run lock check. There is no
   second resolver and no notebook helper.

Coordination message `dispatch-tend-native-digest-coord-1` was delivered to the
worker's fleet control queue at 2026-12-11T14:03:46Z. It states the ownership
boundary and asks for an ACK plus any hard constraints before the worker
regenerates its own context. No duplicate edits were made in the worker's
files.

## Journals handoff bundle

A read-only derived copy of the worker's current untracked Journals runtime
manifest was locked with this Tend/runtime pair, without editing the worker's
worktree:

```text
derived worktree  /home/ajmwagar/work/tend-journals-handoff-1211
manifest          journals-runtime.tend.soil (copied from the worker worktree)
lock              tend.lock.json   sha256 d484a8843c00032aac9232055aa0543f23e740a9951348fa044fc7d933e79f42
context           tend.context.soil sha256 b75016ab7e9d6d377fe044fee82c78f78f5476e41dbe6c62af92d1dfcbb7ec64
packages          1 (journals-runtime@1.0.0)
root sources      2 (lib/math.soil, lib/mu.soil)
context sources   3
```

The context loads and computes through the ordinary interpreter:

```text
("1.0.0" "1.0.0" "x^3 - 3*x + 1")
```

VFS handoff artifacts:

```text
artifacts/tend-native-source-digest-1211/journals-handoff/tend.lock.json
  blake3:177b4189c1917f2028d2d3b24656e89bf47b717591c84c001fe991e374eb34c4
artifacts/tend-native-source-digest-1211/journals-handoff/tend.context.soil
  blake3:40dc0770bd61997ac5882082755763116ebb6ba6b0f20117f7d4ddd5467f69d5
```

The worker should regenerate from its own live sources after any further edits;
this bundle is a reference proof of the handoff shape, not a replacement for
the worker's own context.

## Actual Jupyter execution proof

A real Jupyter kernel (MathLab, `symbolic` bridge) was run against the new
context/loader, without modifying the worker's live checkout:

```text
workspace       /home/ajmwagar/work/journals-native-digest-jupyter-1211
canonical root  /home/ajmwagar/work/jupyter-tend-root-1211
                (canonical jupyter-soil root + tools/tend/digest.soil/context.soil)
kernel          symbolic-tend (venv ipykernel, actual nbconvert --execute)
SOIL_WASM       f3ef98c50eacacfee7f0d4fbfd39ed012f1de438048bd15277c6c3c1d626db2c
TEND_CONTEXT    tend.context.soil
```

The canonical module lists in the proof root/workspace included
`tools/tend/digest.soil` and `tools/tend/context.soil` before the context file.
The kernel loaded the context, then:

```text
mathlab-expression   execution 1  display_data
mathlab-derivative   execution 2  display_data
mathlab-evaluate     execution 3  display_data
mathlab-plot         execution 4  display_data, display_data
errors               []
```

The context source was exactly:

```soil
; generated by tend context; do not edit
; schema tend.context.v1
(tend/context-load "tend.lock.json" "sha256:0b1a982ad32dc9cfe80c59ebb3d732645d6701bff6eaf79b5c6a4d3ab483bb8f")
```

A direct canonical REPL check also returned:

```text
(ok ((:schema "tend.context.v1") (:lock "tend.lock.json")
     (:lock-digest "sha256:0b1a982a...") (:sources 3)))
("1.0.0" "1.0.0")
```

VFS Jupyter evidence:

```text
artifacts/tend-native-source-digest-1211/jupyter/MathLab.executed.ipynb
  blake3:fc3192a27dc0c9f4ae86785c20e93b81501264b0296c0952d2336ceedb116749
artifacts/tend-native-source-digest-1211/jupyter/MathLab.proof.json
  blake3:fc257fe5ac50f16604a4c75270f97a9da96ea2fcf5cce504e95e4b50f9094539
```

## VFS receipt

The same receipt is written through the existing VFS at:

```text
artifacts/tend-native-source-digest-1211/RECEIPT.md
```

with the content id recorded in the Marbles update.

## Residual notes

- `presentation-lower` remains the existing unversioned lower manifest. The
  three user-facing packages (`math`, `mu`, `presentation`) are versioned.
- The native runtime commit is local to the isolated worktree; pushing/release
  remains the delivery loop's authority.
- No Director/MCP repair, no global install, no broad restart.
