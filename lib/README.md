# presentation Tend package — v0.3.0

`lib/presentation.soil` is a reusable, host-free Soil library over the existing
`tools/devex/presentation.soil` typed `repl-result` protocol. It is ordinary
Soil source, not a Spore and not a parallel package registry.

## Journals libraries

The Journals runtime adds versioned root members beside this presentation
package: `lib/mu.soil` 2.0.0, `lib/mu_api.soil` 1.0.0, `lib/signal.soil`
1.0.0, `lib/math.soil` 1.0.0, `lib/data.soil` 1.0.0 and `lib/mycelium.soil` 1.0.0. They are described in
`docs/libraries/` and are verified through the canonical Journals runtime Tend
context in `ajmwagar/soil-jupyter`. They do not add a second resolver or copy a
package body.

## Package manifest

`lib/tend.soil` uses the existing Tend data syntax:

```lisp
(tend
  (version 1)
  (members "presentation.soil")
  (dependency presentation-lower
    (path "../tools/devex"))
  (test "presentation"
    (include "tests/presentation.soil")
    (prelude "../core/prelude.soil")
    (bindings)))
```

The package declares the canonical Common Lisp-style nickname `p`:

```soil
(p:table ("name" "value") (("alpha" "1")) INSPECT)
(p:scope (list 0 1 2 1 0 -1) INSPECT)
```

Aliases are resolved by the canonical Rust package reader, not by string
substitution or notebook-only wrappers. `in-package "p"` also resolves to the
canonical `presentation` package. This is the only alias syntax used; no
`:only` or invented import grammar exists.

Package version is recorded in `lib/VERSION` (`0.3.0`). Machine-readable API
docs and schema are `lib/presentation.api.json` and
`lib/presentation.api.schema.json`; both are source-adjacent and discoverable by
an authorized `soil:index`/package reader. There is no Tend `docs` field in the
current schema, so none was invented.

## Dependency and load order

```text
core/prelude.soil
tools/devex/audio.soil          ; scope/plot SVG generation
tools/devex/presentation.soil   ; stable low-level protocol
lib/presentation.soil           ; package "presentation"
```

The library has no WIT imports, host calls, assets, or runtime install step.
The package test copies the package into a temporary directory and loads it with
the low-level dependencies:

```sh
SOIL_WASM=/path/to/soil-wasm.wasm scripts/test-presentation-package.sh
```

## Exports

```text
table table* plot plot* json image audio scope spectrum present
image-entry audio-entry
```

`table` and `plot` are macros over literal syntax and expand to qualified
`presentation:table*` / `presentation:plot*`. Literal columns/rows/data are
captured without evaluation; the inspection argument is evaluated once.
Computed lists use `table*` / `plot*`. `scope` and `spectrum` are ordinary
functions that render caller-supplied time-domain samples or frequency bins as
passive SVG; neither performs a hidden FFT. Invalid descriptors return a typed
`(err ((:kind presentation-error) ...))` value.

## Import contract

Qualified access:

```soil
(presentation:table ("name" "value") (("alpha" "1")) INSPECT)
(presentation:scope (list 0 1 2 1 0 -1) INSPECT)
(presentation:spectrum (list 0 1 4 1 0) INSPECT)
(presentation:image PATH SHA256 BYTES INSPECT)
(presentation:audio PATH SHA256 BYTES INSPECT)
```

Package import:

```soil
(defpackage "app" (:use "presentation") (:export "show"))
(in-package "app")
(defun show (inspect)
  (table ("name" "value") (("alpha" "1")) inspect))
```

Soil package semantics support `:use` and qualified access. `:use "presentation"`
imports **all** exports. There is no `:only`, alias, nickname, or re-export
grammar in the current runtime. Use qualified names for selective access; a
`:use` collision is an ambiguous-symbol error.

## Tend gap and smallest fix

Verified current Tend behavior:

```text
- members are parsed and concatenated by tend build
- dependency path/git records are parsed and emitted
- tests are parsed
- there is no source import/require grammar
- there is no dependency resolver, fetch, or install command
- tend build does not load dependency members
```

The package manifest declares the lower-level path dependency, but `tend build`
does not resolve it. The clean package test therefore supplies the dependency
sources explicitly after loading the package from a temp directory.

Smallest useful fix, using existing syntax only:

```text
In tend build/test input expansion, for each (dependency NAME (path DIR)):
  read DIR/tend.soil with the existing tend/manifest parser,
  expand that package's members, and prepend those source paths.
No new manifest grammar, registry, or lockfile is needed for local path deps.
```

Do not invent an import grammar or a second registry. A Spore is only needed when
a library requires host capabilities/assets; this one requires neither.
