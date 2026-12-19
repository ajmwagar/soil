# Composing Soil components through Loam

Status: first executable vertical, 2026-12-05. Canonical `ajmwagar/soil` stays
Rust-free; the provider and consumer are Soil source compiled to WASM components,
and Loam owns linking, grants and the host capability.

## What is actually supported

### Soil import/export syntax

Soil has two different surfaces, and they are not interchangeable:

- `(import "pkg/interface@version" "function" local-name (core-types...) result)`
  is a **core canonical-ABI import**. The types are flattened core types
  (`i32`, `i64`, `f32`, `unit`), not WIT types. A multi-value WIT result is
  passed as an extra pointer parameter by the canonical ABI, so the import
  returns `unit`.
- `(export name (param type)... -> type)` is a **WIT contract declaration**.
  It does not implement anything. `defun`/`defun-export` supply the body.
- `(defun-export name ... -> (list record))` lowers a record-list literal. It is
  the original canonical-ABI slice and remains the right tool for data-shaped
  results.
- `(defun-export-i32 name body)` is the scalar interface slice added here. The
  body is arbitrary Soil code that ends in one `i32`; `(interface "facets")`
  supplies the export prefix.
- `(defun-core-export-i32 name "pkg/interface@version#function" (params) body)`
  is for a world export owned by another package, such as
  `wasi:cli/run@0.2.0#run`.

The WIT emitter only emits **exports**. An imported interface must be supplied
to `wasm-tools component embed` as WIT, with the exact package name, interface,
version and types the host implements. The core import name and the WIT import
name must agree; for an external package import use the fully-qualified
`pkg/interface@version` core name (do not add `cm32p2|` unless the WIT world
declares the interface locally).

### Declared export vs executable export

A `(export ...)` form is a declaration. It becomes an executable component
export only after:

```text
Soil source -> core WAT -> wasm-tools component embed WIT --world ... \
  -> wasm-tools component new -> wasm-tools component wit
```

`wasm-tools component wit` showing `export marbles:facade/facets@0.1.0;` is the
proof. A `defun` alone, or a WIT file alone, is not a component.

### Compiled WASM vs live image

This vertical uses **compiled WASM** and the normal Spore lifecycle:

```text
loam install provider  -> installed Spore under the provider root
loam install consumer  -> verifies grants, composes provider, writes runtime.wasm
loam run marbles-compose --records-root ... --book ... --collection ...
```

The live image path (`loam image plan/start`) is a different execution path. It
builds an `ImageHostPlan` of provider digests and starts `soil-image` with that
plan as metadata. It does not instantiate providers through this linker. This
document therefore makes no live-image or hot-patch claim. A live provider
patch needs a Loam-side image bridge that links the plan, not just serializes it.

### Loam composition and grants

For a function-only provider, Loam's `PluginRegistry` indexes the component's
non-WASI exports. `loam install` scans `--provider-root`, finds the provider that
exports the consumer's imported interface, and `wasm-compose` bakes the provider
into `runtime.wasm`. The recorded `composition_key` identifies the consumer +
provider + interface composition.

Authority is checked in three places:

1. **Provider manifest:** the provider's own imports must be declared in its
   `[grants]`. Exporting an interface does not grant records or any other
   capability.
2. **Consumer manifest:** the consumer's imported provider package must be
   declared in its `[grants]` (or `requires` for a standalone command).
3. **Host linker:** `CommandRunner` links only capabilities named by the
   consumer's effective `requires`. A composed provider still needs the host to
   link its imports; a consumer that omits `soil:records` cannot give the
   provider ambient records authority.

Duplicate providers are refused rather than shadowed. A provider version
mismatch is a missing binding, not a fallback.

Limits, confirmed by this slice:

```text
function exports only for runtime linking
resource exports are not proxied by the runtime linker
async exports are refused
resource imports should be composed at install time
Loam's command runner links: soil:records, soil:time, soil:unibus,
  soil:mcp, soil:streams
```

## The vertical in this repository

```text
tests/component-compose-provider.soil
  imports soil:records/records@0.1.0.scan
  exports marbles:facade/facets@0.1.0.record-count
  reads result<page,error> from the canonical indirect return area

tests/component-compose-consumer.soil
  imports marbles:facade/facets@0.1.0.record-count
  exports wasi:cli/run@0.2.0
  succeeds only when the real count is 1
```

`scripts/test-component-compose.sh` builds both, installs and composes them
through Loam, seeds one record through the same records SQLite shape the host
uses, and runs the command. It also asserts:

- no records binding -> linker refusal (`soil:records` is not ambient);
- consumer without the facade grant -> manifest refusal;
- provider without its own records grant -> manifest refusal;
- consumer at `facets@0.2.0` against provider `@0.1.0` -> missing binding;
- duplicate provider -> `already provided` refusal;
- composed runtime imports `soil:records` and exports `wasi:cli/run`, with no
  sidecar and no HTTP surface.

## Soil Framework Alpha vertical

`docs/marbles-alpha.md` records the first real Marbles task provider/consumer on
top of this composition path: a scalar facade over the existing `soil:records`
host, real create/read/compare-and-swap transition, an exported WIT consumed by
a second Soil component, and the Loam safe-point live-image slice. It is an
isolated Alpha gate, not a shared production book.

## Other higher-level WIT targets

| Target | Existing foundation | What can stay in Soil | Blocker before a real vertical |
| --- | --- | --- | --- |
| Docs | `soil:vfs`, VFS/CAS host, existing document model | path/read/projection facade, metadata, revision checks | typed docs WIT and a document model owner; current component compiler still lacks general string/list decoding |
| Sheets | VFS/CAS plus IronCalc as an existing native engine | sheet metadata, ranges, command facade, validation | IronCalc must stay a justified native primitive below WIT; do not reimplement the engine in Soil |
| Agents | `soil:inference`, `soil:records`, `soil:unibus` | budgeted prompt/tool facade, task projection, event shaping | inference streams/resources are not proxied by Loam's runtime linker; use install-time composition |
| Search | `soil:index` browse/search/knn/state/refresh | query shaping, result projection, ACL-before-retrieval facade | Loam's command runner does not currently link `soil:index`; add it to the host profile before claiming a facade |

These are adapters over the existing capabilities, not a second data model and
not a second HTTP service.

## Descriptor exposure

Loam already has a manifest-declared `[[operations]]` contract that projects to
CLI and MCP, but it is **not generated from WIT**. Today a Soil provider's
exports are discoverable by `loam plugin list`/`inspect`; they are not
automatically a CLI command or MCP tool. The next generator should take
`wasm-tools component wit -j` plus the provider manifest and emit the common
descriptor, so a WIT export does not require a hand-written command or a Rust
host to become callable.

## Live image provider seam

`tests/component-live-provider.soil` keeps the same facade and adds the generic
`loam:image/handler@0.1.0` import. `tests/component-live-consumer.soil` exports
`probe` for Loam's native live image. The live host and the safe-point REPL are
documented in `mycelium-linux/loam` `docs/live-image.md`; this repository's
`scripts/test-component-live.sh` builds and composes the two Soil components.

The handler is host state, not compiled-code hot swapping, and the first slice
is transient: restart replay and durable VFS patch rollback are not part of it.

## Remaining compiler/linker gaps

- General canonical-ABI **decoding** in Soil (strings, lists, records, options)
  is still manual pointer arithmetic; this vertical reads only the page length.
- Scalar interface exports are new and deliberately narrow (`i32` result).
- Resource exports and async exports are outside Loam's runtime linker.
- The image path is not wired to this linker.
- `soil:index` is absent from `RUNNER_CAPABILITIES`, so the runner cannot yet
  host the search facade this document proposes.
