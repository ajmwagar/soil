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
commit    bec2c8bfa234a06b4fd4f84d116417df54c05b39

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
- Previous eight fixture steps are preserved; step 5 now tampers with every
  locked source plus the manifest.

## Benchmark

Native builtin, Agora One, isolated worktree:

```text
canonical math -> Mu -> Present -> presentation-lower   36,696 bytes   56 ms
representative root source                            1,048,576 bytes   46 ms
```

Portable fallback on a legacy image (no `sha256-bytes` builtin):

```text
sha256("abc")   ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad
sha/native?     false
elapsed         2.612 s for one 64-byte block
```

This is the intended compatibility path only; the previous 16 KiB pure-Soil
lock took about 346 s.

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
TEND-PACKAGE-OK clean=/tmp/tend-package.fmev0w/app
lock=2d3ecc84f817a6ccf2bccb25f613f9f00d5b5c8343477a9c9047e9e312d8fe48
```

Canonical package/digest gate:

```sh
PATH=/home/ajmwagar/.local/opt/wasmtime-v48:$PATH \
SOIL_WASM=/home/ajmwagar/work/soil-rust-native-digest-1211/target/wasm32-wasip2/release/soil-wasm.wasm \
./scripts/test-tend-native-digest.sh
```

```text
canonical sources=7 bytes=36696 (~36 KiB)
canonical-lock-ms=56 lock=9f682fbb2335286d45b84738859536b1bda0658816671ec92ae2e520b8cb0786
canonical-context answer=(6 4 3.5355339059327378 true)
tamper-sources=8
big-bytes=1048576 digest=sha256:37cb9feddde9135548ad1c4de7afb0a7b9e16e9b311b825181f88c2b96cf60ee
big-lock-ms=46
TEND-NATIVE-DIGEST-OK canonical-ms=56 big-ms=46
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
199 passed, 0 failed, 0 skipped
```

This preserves the prior 198-test gate and adds the native/fallback
cross-check test.

## Source receipts

```text
96c0d9792e2850babe002e0d0240cd65d181fa4e2df8df23f22c3f4e666389fb  tools/tend/digest.soil
c601841fa9664c577ba138fa346c9a72119d36f6b67fcd74d6a85651400e691d  tools/tend/lock.soil
da0d4dc45802bc14a1a30ebc3480a0511e3553b57a74fe77f06ebe85c922e32d  lib/tend.soil
73d723d74b4aafc0574a9d919380f761b344bff4b2a463a3e16b543d577ab62d  tests/tend.soil
6a45933e491832cf29917bddd830c3a7717fc91eb08820b30e3569d2e913cf65  scripts/test-tend-package.sh
222d57e2499755eb319950406dc37b896efdbd1a6ffd8ec5c7adb094d0104b4e  scripts/test-tend-native-digest.sh
7ab46ec402b23d9cbd2f0190edc77ad164733fda71eb794ddf7562560ecc96bf  tests/fixtures/tend-package/app/src/app.soil
64dd51523d4a3d81dc04e9e42ca0f28596a9a664b25ca5bf14ced3ca7d83fb6f  tests/fixtures/tend-package/app/src/helper.soil
94844f0176b7f162f13093734c8df9d7afeb9f2980bf67b4128d043d88276c94  docs/tend-package-context.md
c8ac484e8743603c8fbe074df14e9439a767950144f9d5dfb56fd68cd8824b3b  tools/tend/README.md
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
3. Keep passing `tend.context.soil` before notebook/user source and keep
   `TEND_CONTEXT`/`TEND_WORKSPACE` as the kernel already expects. The context
   shape and relative load lines are unchanged.
4. `tend context --check` is the fail-closed pre-run check. There is no second
   resolver and no notebook helper.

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
context           tend.context.soil sha256 93524099ca4551c2c54982ad37bb6d0d951fcbd1f43da1a49362a8bf19a72d49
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
  blake3:c9438372a19fe24126c72a5d19bb8fdcd4fc276c8b6aaf8920a5a5ef77b44f2f
```

The worker should regenerate from its own live sources after any further edits;
this bundle is a reference proof of the handoff shape, not a replacement for
the worker's own context.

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
