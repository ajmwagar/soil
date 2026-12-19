# tend

Data-only project manifest and build tool.

```lisp
(tend
  (version 1)
  (members "core/*" "std/*" "tools/*")
  (command "fmt"
    (summary "Format Soil sources")
    (run "tools/tend/fmt.soil" "main")))
```

`tools/tend/run.soil` is the execution seam. It loads the target source,
resolves the named function, and applies the command args.

Run under Wasmtime:

```sh
wasmtime run --dir . target/wasm32-wasip2/release/soil-wasm.wasm \
  --prelude core/prelude.soil \
  --call main \
  std/bindings/wasi-io.generated.soil \
  std/bindings/wasi-cli.generated.soil \
  std/wasi/stdio.soil std/wasi/fs.soil \
  tools/tend/manifest.soil tools/tend/dispatch.soil tools/tend/run.soil \
  tools/tend/main.soil --arg fmt
```

## Component WIT mapping

A component maps source packages to WIT interfaces at the manifest level, not
in each implementation file:

```lisp
(component "acme:counter@0.1.0"
  (world "counter")
  (wit "wit/counter.wit")
  (interface "acme:counter/math"
    (package "acme/counter"
      (source "counter.soil")
      (export "add" "greet"))))
```

`tend/wit-plan` returns the mapping as data for the compiler or build step.

## Init

```sh
tend init spore my-app
tend init library my-lib
tend init plugin my-plugin
tend init workspace my-spores
```

`init` refuses to overwrite an existing file. It writes the manifest, source
stub, test stub, and README for the selected package kind. A Spore project uses
one source manifest, `spore.soil`; there is no `spore.toml` split.

## Build, install, and live edit a Spore

`tend build` has one package pipeline for both Spore forms:

- a live-image Spore (no `(package ...)` / `(world ...)` directives) builds to
  `build/spore/` with `spore.soil`, `app.html`, `app.soil`, and `spore.lock`;
- a WIT component Spore still lowers to `build/module.wat` / `world.txt` for
  the host componentizer.

```sh
tend init spore hello
cd hello
tend build
loam install build/spore --root "$ROOT" --allow-unsigned-dev
```

The built `build/spore` directory is the installable source Spore package.
`tend run` stages the same `spore.soil` + `app.html` + `app.soil` layout under
`.tend/image/`.

In `tend repl`, successful top-level `defun` / `defconst` / `defmacro` forms are
also appended to `src/main.soil` by the REPL wrapper, so a live edit persists to
the project git worktree; run `tend build` again to refresh the installable
package.

## Local editable preview

```sh
tend init spore hello
cd hello
tend run --port 8799      # http://127.0.0.1:8799/?image=preview
tend repl                 # attach to the same live image
```

`tend run` prepares `.tend/image/` from the manifest members using an
explicit Loam `--workspace` grant, starts an isolated `loamd`, and serves a
preview shell gated by the source manifest `loam:image` grant. The preview
source defines `tend-app/title`, `tend-app/initial`, `tend-app/update`, and
`tend-app/render`; `tools/tend/preview.soil` owns the readback/action helpers.
The same image survives source definition edits and counter clicks; `tend repl`
evaluates lines against that image. `scripts/smoke-tend-preview.sh` (installed
as `tend-smoke`) is the repeatable clean-prefix check.

## Package context, lock and API

The generic package path extends the manifest reader with `tend lock`,
`tend context` and `tend api`. It resolves existing `(dependency … (path …))`
and `(dependency … (git URL REV))` forms, records source digests in
`tend.lock.json`, and emits a data-only `tend.context.soil` that calls the
canonical `tend/context-load` with the lock path and expected lock digest. The
same context is consumed by an ordinary REPL/image and by the Journals kernel.

Hosts load `std/bindings/soil-digest.soil`, `tools/tend/digest.soil` and
`tools/tend/context.soil`, then the context file. The loader verifies the lock
digest, schema, root manifest, every package/root source digest and byte count,
rejects absolute and `..` paths, and loads only verified source strings. Missing
capabilities and verification failures are typed errors; a host fails closed on
an `(err …)` result.

Git dependencies resolve only from `$TEND_CACHE/git/<blake3(url)>/<rev>`;
an optional fourth element names a package subdirectory inside the cached
repository:

```soil
(dependency "mu@0.3.0"
  (git "https://github.com/ajmwagar/soil.git" "<40-hex-revision>" "packages/mu"))
```

Tend does not spawn a process or use the network. Missing dependencies, stale
locks, missing root digests, git provenance mismatches and source digest
mismatches are typed errors. The lock records every transitive package and every
root member, and source digests use the host-computed BLAKE3 content id from the
`soil:digest` WIT capability (`blake3:<64 hex>`, the same identity as
`soil:vfs`). There is no pure-Soil hash fallback and no host-free digest
builtin in the Tend path. `tend prepare` (live preview) and `tend build` both
consume the verified dependency-first source order from the lock resolver; they
do not invent a second dependency graph. See
[`docs/tend-package-context.md`](../../docs/tend-package-context.md) for the
schema and ownership boundary.

## Portable CAS and materialize

`tend lock` also stores each locked manifest and source byte string once in the
local content-addressed store `$TEND_CAS` (default `.tend/cas`), under
`blake3/<64-hex>`. The same `tend.lock.json` records the deduplicated `:objects`
inventory. `$TEND_CAS` may point at a shared directory when the host preopens
it; the installed `tend` wrapper preopens `$TEND_CAS` when it is set.

```sh
tend cas                  # populate missing objects from verified source files
tend cas --check          # verify lock + CAS only; needs no source tree/cache
tend materialize          # write the locked project from CAS into a fresh dir
tend materialize --check  # verify lock, object references and safe paths only
```

`materialize` rejects paths that are absolute or contain `..`, refuses to
overwrite a different existing file, verifies every `blake3:` object before
writing, writes package/root files plus the generated `tend.context.soil`, and
does not resolve or fetch anything. The same lock and object contract can be
backed by a VFS store later; this slice uses ordinary filesystem objects and
copies, with no symlink/reflink projection or live-image loader yet.
