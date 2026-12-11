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
when online.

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

The lock is `tend.lock.json`, schema `tend.lock.v1`. It records the manifest
digest, each package path/version/kind, each package manifest digest, every
source path and SHA-256 digest, and the load-order context. A changed source or
manifest is rejected until `tend lock` is rerun.

## Source digests and current limit

`tools/tend/digest.soil` implements SHA-256 in host-free Soil using only the
bootstrap arithmetic surface. It matches standard vectors (empty, `abc`, a
multi-block string). It is intentionally the only digest implementation so the
lock is portable across the bootstrap runner and a compiled image.

The pure-Soil bit loop is acceptable for small packages and fixtures, but it is
slow on 10 KiB+ sources. A full lock of the current Present+Mu package set has
not been claimed; that needs either a native content-hash seam from the
platform owner or a larger bounded test window. The fixture acceptance gate uses
small real packages and full negative/offline/version tests.

## File ownership

This lane owns:

```text
tools/tend/{digest,lock,api,init}.soil
tools/tend/{main,run,dispatch}.soil changes
packages/mu/, packages/math/
tests/fixtures/tend-package/
scripts/test-tend-package.sh
docs/tend-package-context.md
```

The Journals worker owns notebooks, kernel/bridge code, `lib/mu.soil`, and live
SignalLab/MathLab changes. This lane adds package manifests and copied canonical
Present lower/library sources from the Mu gallery branch; it does not edit the
worker's notebook or UI files.

## Acceptance

```sh
SOIL_WASM=/path/to/soil-wasm.wasm \
  scripts/test-tend-package.sh
```

The gate proves: clean checkout, local and pinned git dependencies, lock/source
digests, offline cached replay, typed missing dependency, digest mismatch,
version update changing computation, package-qualified imports, executable
doctests, generated API reference, and no copied dependency bodies or absolute
loads.
