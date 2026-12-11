# Tend package and workspace context

This is the generic library path used by ordinary Loam REPL images and by the
Journals kernel. It extends the existing Tend manifest grammar; it does not add
a registry, a second resolver language, or a notebook-specific loader.

## Grammar

A package keeps using the existing forms:

```lisp
(tend
  (version 1)
  (members "lib/*.soil")
  (dependency "math-lib@2.0.0" (path "../math-lib"))
  (dependency "external-math@1.0.0"
    (git "https://example.invalid/external-math.git" "40-hex-revision")))
```

`name@version` is the package identity recorded in the lock. The `@version` is
plain manifest data, not new syntax. Path dependencies resolve a sibling
`tend.soil`; git dependencies resolve only from the content cache:

```text
$TEND_CACHE/git/<sha256(url)>/<revision>/
  tend.soil
  lib/...
```

Tend never shells out and never performs network I/O. A missing cached git
revision is a typed error; populate the cache with the existing git/VFS owner
when online. Relative paths are normalized before use, so a dependency may
refer to a sibling of its own package even when the caller resolved it through
a longer relative path.

## Commands

```sh
tend lock                 # resolve path/git deps, write tend.lock.json + tend.context.soil
tend lock --check         # verify manifest, package bytes and context without writing
tend context              # return the verified context text
tend context --check      # verify only
tend api                  # generate API.generated.md from the locked package context
```

`tend.context.soil` contains only relative `(load (value (fs/read "…")))`
forms in dependency-first order. It is the same package context for:

```sh
# ordinary REPL/image
soil repl --load tend.context.soil

# Jupyter/DevEx: pass tend.context.soil before the user notebook source in the
# canonical module list; do not hand-maintain an absolute --load list.
```

## Lock schema

The lock is `tend.lock.json`, schema `tend.lock.v1`. It records:

- the root manifest path and SHA-256 digest;
- every transitive package name/version/kind/path and manifest SHA-256 digest;
- every package source path, byte count and SHA-256 digest;
- every root source path, byte count and SHA-256 digest;
- pinned git `url`/`rev` provenance for git packages;
- the dependency-first context load order.

`tend lock --check` rejects a stale manifest digest, a missing root digest
section, a missing source, a package or root source digest mismatch, a git
package whose pinned provenance does not match its cache path, and a missing
context source. It performs no network access and does not require the git
origin; the cached revision is enough.

## Source digests

The lock identity remains `sha256:`. On a current Soil image,
`tools/tend/digest.soil` probes the host-free `sha256-bytes` builtin once and
uses it for source, manifest and git-cache digests. The builtin hashes the exact
UTF-8 bytes of a string (or an explicit byte list); it is a pure Rust runtime
computation, not a capability, so it needs no grant, host call, clock, network,
or process.

An older bootstrap image without the builtin keeps the portable pure-Soil
SHA-256 fallback in the same file. The probe uses `try-eval`; both paths produce
the same standard vectors and therefore the same lock bytes. The fallback is
only for legacy images and small inputs: it is arithmetic-only and slow above a
few kilobytes.

Measured on Agora One with the native builtin:

```text
canonical math -> Mu -> Present -> presentation-lower   36,696 bytes   51 ms
representative root source                            1,048,576 bytes   51 ms
portable fallback, 64-byte block / legacy image            64 bytes  ~2.6 s
```

## Validation and acceptance

The fixture gate (`scripts/test-tend-package.sh`) keeps the original eight
steps: deterministic lock/context, real imports and computation, offline cached
git replay, typed missing dependency, typed digest mismatch, version/source
update changing computation, generated API reference from real exports, and no
copied package bodies. Step 5 now tampers with every locked source, including
root members, and also checks manifest tampering.

`scripts/test-tend-native-digest.sh` exercises the full canonical package path:

```sh
SOIL_WASM=/path/to/soil-wasm.wasm \
  scripts/test-tend-native-digest.sh
```

It independently cross-checks every package and root source digest with Python
`hashlib.sha256`, verifies byte counts, proves the lock is deterministic, runs
`lock --check` with no cache/network, executes the canonical context, tampers
with every source and the manifest, and benchmarks the ~36 KiB canonical set and
a 1 MiB source.

## File ownership

This lane owns:

```text
tools/tend/{digest,lock,api,init}.soil
tools/tend/{main,run,dispatch}.soil changes
packages/mu/, packages/math/
lib/tend.soil, lib/README.md, lib/tests/presentation.soil
tests/fixtures/tend-package/
scripts/test-tend-package.sh, scripts/test-tend-native-digest.sh
docs/tend-package-context.md
```

The Journals worker owns notebooks, kernel/bridge code, `lib/mu.soil`,
`lib/math.soil`, integrations/jupyter, and live SignalLab/MathLab changes. This
lane declares package context and does not edit the worker's notebook or UI
files.
