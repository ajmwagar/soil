# Tend package context — 2026-12-11

Task: `tend-package-context-generic-1211` (parent `journals-tend-package-context`).
Lane: generic Tend library/package path only. No notebook, kernel, service, or
global-install changes.

## Revision

```text
repo    /home/ajmwagar/src/fungOS/soil
worktree /home/ajmwagar/work/tend-package-context-1211
branch  feat/tend-package-context-1211
base    feat/journals-reactive-hard-timeout-1211  1dd2140
commit  2a5b81cc99c3c30f3865e200927f2e04f2a7750d
```

## Toolchain used

```text
wasmtime 48.0.11 (4a166e807 2026-12-04)
soil-wasm sha256 fb914178c7eae8b205fb175bf763942abde11e7ac115d0e5857d52f1d42700b0
```

## CLI

```sh
tend lock                 # resolve path/git deps; write tend.lock.json + tend.context.soil
tend lock --check         # verify manifest, package source digests and context
tend context [--check]    # same package context consumed by REPL/Journals
tend api                  # generate API.generated.md from the locked source roots
```

Manifest grammar is the existing `(dependency "name@version" (path …))` and
`(dependency "name@version" (git URL REV))`. Git deps resolve only from
`$TEND_CACHE/git/<sha256(url)>/<rev>/`; Tend performs no process/network I/O.

## Acceptance command and result

```sh
cd /home/ajmwagar/work/tend-package-context-1211
PATH=/home/ajmwagar/.local/opt/wasmtime-v48:$PATH \
SOIL_WASM=/home/ajmwagar/work/soil-rust-p0-output-1211/target/wasm32-wasip2/release/soil-wasm.wasm \
./scripts/test-tend-package.sh
```

```text
[1/8] lock + deterministic context
[2/8] same context imports and computes
[3/8] offline cached replay after removing the origin
[4/8] missing dependency is typed
[5/8] digest mismatch is typed
[6/8] version/source update changes computation
[7/8] API reference is generated from real exports
[8/8] no copied package bodies
TEND-PACKAGE-OK clean=/tmp/tend-package.AK6d48/app
lock=c5e848e30a1212ef64121340f136d7054b8d19699fd4999a7bae62b03c02278c
```

Core suite on the same worktree:

```sh
PATH=/home/ajmwagar/.local/opt/wasmtime-v48:$PATH \
SOIL_WASM=/home/ajmwagar/work/soil-rust-p0-output-1211/target/wasm32-wasip2/release/soil-wasm.wasm \
./scripts/run-core-tests.sh
# 198 passed, 0 failed, 0 skipped
```

## Source receipt

```text
4c8afe6b3e8f36755e40d9014d7bdee5d2745fbe26c9d010970e4370bae38c24  tools/tend/digest.soil
7a4c2984a0758c8de9c8e58ebdc55cf0192696d988ade9a497e8a16b25cbfe42  tools/tend/lock.soil
6900d8ecbe4dcef477665097edb3c43bc9b7cc466eca4a2d9f54cbab37566715  tools/tend/api.soil
b7d14576489bbbf059fb0e12e0f88a8083cf1ccfc86f8743894a91c6926dc8db  packages/mu/tend.soil
8d521a7a740ab5b2f20fe4cc4128e04f8376d0781c9a5fb29bfbceedbf83fa48  packages/math/tend.soil
0984777977ecb0d1a62f64c9eabd6a2175c00f6b879f39f7919af02bee666795  packages/math/lib/math.soil
78a4f5568dc4239b098cccbaf06f7fdf93267f435230d055cfba135e799766b4  scripts/test-tend-package.sh
```

Lock schema: `tend.lock.v1`. It records the manifest digest, package
name/version/kind/path, package manifest digest, every source path + SHA-256,
and the dependency-first context list. `tend lock --check` rejects stale
manifests, missing sources and digest mismatches.

## Packages

```text
lib/presentation.soil + lib/tend.soil   canonical Present library (copied from
                                        feat/mu-gallery-canonical-1209)
tools/devex/{audio,presentation}.soil   canonical lower-level Present/audio
tools/devex/tend.soil                   package manifest for the lower layer
packages/mu/tend.soil                   Mu package -> ../../lib/mu.soil (worker-owned)
packages/math/                          high-level stats/signal wrapper + doctests
```

`lib/mu.soil` remains the Journals worker's file and was not edited.

## Limitation / blocker

> Superseded by `docs/receipts/tend-native-source-digest-1211.md`, which adds the
> generic native `sha256-bytes` seam, full root/transitive source digests, and
> the canonical math/Mu/Present lock while keeping the pure-Soil fallback.

The pure-Soil SHA-256 is correct and portable (standard vectors and multi-block
inputs pass), but the arithmetic-only bit loop is slow on 10 KiB+ sources. The
full Present+Mu package set (about 36 KiB of canonical source) was not locked in
this bounded window; a generic native content-hash seam from the platform owner,
or a longer bounded lock job, is required before claiming the entire golden path
complete. The fixture gate fully exercises lock, offline cache, negative cases,
version change, docs and clean-checkout imports on small real packages.

## Journals handoff

Journals worker owns notebooks/kernel/UI. To consume this lane:

1. Materialize package context with `tend lock` (or copy the verified
   `tend.context.soil`/`tend.lock.json` from the package root).
2. Add `tend.context.soil` before the notebook/user source in the canonical
   module list; it loads dependencies first with relative paths.
3. Use `tend context --check` before a live run and fail closed on a typed
   stale/missing/digest error.
4. Keep using `lib/mu.soil` as worker-owned; do not create a second notebook
   resolver or inline helper copies.
