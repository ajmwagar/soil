# Soil Framework Alpha — Marbles provider/consumer

Status: the smallest real Marbles task vertical, 2026-12-06. This is an
**isolated Alpha slice**, not a shared production Marbles book and not the
self-hosted fixed point.

It reuses the PR #56/#57 component-composition pattern and the existing
`soil:records` host. No Rust, storage backend, sync engine, scheduler, or second
data model was added to `ajmwagar/soil`.

## What is proven

```text
Soil source
  -> compiler/core.soil on soil-wasm.wasm (bootstrap runtime)
  -> core WAT
  -> wasm-tools component embed/new
  -> Soil provider + Soil consumer
  -> Loam install/compose
  -> real soil:records create, read and compare-and-swap transition
  -> exported marbles:facade/facets@0.1.0 consumed by the consumer
```

The bootstrap label is exact: the compiler is Soil source, but it runs on the
checked-in `soil-wasm.wasm` interpreter. This is the canonical compiler path, not
the fixed-point self-hosted compiler binary.

## Application shape

The provider owns one stable entity:

```text
collection: tasks
id:         task/soil-alpha
schema:     marbles/task
body:       {"state":"open"} | {"state":"closed"}
```

The facade is deliberately scalar because the bootstrap component target lowers
i32 exports and manual canonical-ABI imports, not general record/string
arguments:

```wit
record-count: func() -> u32;
task-create: func() -> u32;
task-read: func() -> u32;
task-transition: func() -> u32;
```

`task-read` returns `0 = open`, `1 = in_progress`, `2 = closed`,
`3 = missing/error`.

Create and transition use `soil:records.compare-and-swap`, not a blind upsert:

- create uses `expected = none`, so an existing task is not overwritten;
- transition scans the exact current revision/origin and uses
  `expected = some(version)`, so a newer writer wins.

The CAS parameter record is written by `set-cas-params` because the canonical
ABI spills its 21 flat parameters through one pointer. The scan page and entry
body offsets are documented beside the code.

The consumer imports only the facade and exports `wasi:cli/run`. It does not
receive ambient records authority; the provider holds the records grant.

## Reproduce

Command slice:

```sh
./scripts/test-marbles-alpha.sh
```

The script builds both components, checks the exported WIT, installs and
composes through Loam, runs on an isolated SQLite-backed Records root, and
checks:

```text
first run: missing -> create -> close
row: task/soil-alpha | marbles/task | {"state":"closed"}
second run: already closed, no rewrite
revision stable across restart
newer writer revision 99 preserved
provider records grant is mandatory
```

Two-device slice:

```sh
LOAM=/path/to/loam/target/debug/loam \
./scripts/test-marbles-alpha-sync.sh
```

Live-image slice:

```sh
LOAMD=/path/to/loam/target/debug/loamd \
LOAM=/path/to/loam/target/debug/loam \
./scripts/test-marbles-alpha-live.sh
```

The live package imports `soil:records` and `loam:image/handler`, composes a
`probe: func() -> u32` consumer, and starts a native `loamd` image with an
isolated context VFS and Records root. The authorized REPL proves:

```text
start:              generation 1, probe 2 (closed task)
(patch record-count 7) -> generation 2, same PID, probe 7
records row:        still {"state":"closed"}
(clear)             -> generation 3, probe 2
(patch record-count 9) -> durable activation
stop + start        -> generation 4, probe 9
(rollback)          -> generation 5, probe 2
unauthorized actor  -> refused
```

`loam:image/handler` is a safe-point override, not compiled-code hot editing.
The underlying task record is not touched by the live patch.

## Exact gates and blockers

### Bootstrap compiler

The component target now has `i64.store` and `i64.const` expressions, needed to
write the 64-bit expected revision and updated timestamp in the CAS parameter
record. This is a small compiler slice, covered by the Alpha test. It is still
the bootstrap runtime, not a fixed point.

### Loam live image

The merged Loam #239 host-capability plan is required for the host handler. The
compiled-artifact gate additionally requires merged Loam #252 (durable artifact
replacement) and #253 (the Marbles Alpha replacement exercise). The installed
system `loamd` and the already-built Dec 5 debug binary predate #252/#253, so
the replacement proof below runs against the current Loam source tree and is
not a claim about the installed binary. No production install or restart was
performed.

### Two-device sync

The application-level two-device exchange is proven in an isolated scope over
the existing `soil-sync` records transport:

```sh
LOAM=/path/to/loam/target/debug/loam \
SOILSYNC=soil-sync \
./scripts/test-marbles-alpha-sync.sh
```

Observed:

```text
A create:  task/soil-alpha open, exact revision/origin
A -> B:    same id/schema/body/revision/updated_hlc/origin
B close:   task/soil-alpha closed, B revision/origin
B -> A:    A receives B's exact revision/origin
A delete:  tombstone deleted=1
A -> B:    B receives the same tombstone revision/origin
replay:    no-op; tombstone preserved
```

`soil-sync` is the existing Mycelium-authorized Unibus/Iroh records transport.
The test uses two temporary endpoint keys, a retained test-issuer permit, two
isolated `records_root`s, loopback Iroh addresses, and a disposable book
`test/soil-alpha`. It does not touch a production book or a running production
sync process.

The same host primitives remain separately verified:

```text
loam records_host::tests::changes_paginate_tombstones_and_apply_across_hosts
  -> 1 passed
loam records_host::tests::compare_and_swap_rejects_a_stale_writer_and_allows_delete
  -> 1 passed
```

A **shared production Marbles book** is still blocked by
`fpl-conv-native-shared-marbles` (Shared Marbles + HLC normalization),
`fpl-bootstrap-vqhm` (HLC unit normalization),
`mycelium-pyvk` (VFS/Records collaboration sync), and
`FuturePresentLabs/FuturePresentLabs-7y36` (durable peer sync).

### Current Loam artifact

The two-device and live-image tests use the already-built merged Loam #239
runtime at `target/debug/loam` and `target/debug/loamd`; no stale system binary
and no production daemon restart are used. The command slice for this repo can
also run under the installed `loam`; the current-artifact path composes the
provider into each consumer with `loam plugin compose` and declares only the
host `soil:records` grant on the resulting command package.

### Compiled artifact replacement after the Loam gate

Loam #252 now implements a separate compiled-artifact activation head, and #253
exercises it on the Marbles Alpha image. The exact source test is:

```sh
CARGO_TARGET_DIR=/path/to/loam/target \
cargo test -p loam --lib \
  live_image::live_tests::compiled_replacement_runs_on_the_marbles_alpha_image \
  -- --nocapture
```

Observed at Loam source `d7dc214` on 2026-12-06:

```text
running 1 test
test live_image::live_tests::compiled_replacement_runs_on_the_marbles_alpha_image ... ok
test result: ok. 1 passed; 0 failed
```

What that proves: `(replace PATH SHA256)` verifies the exact artifact fingerprint,
stages a new component instance using the existing linker, commits a durable
generation, and restart replay selects the replacement. `(rollback-artifact)`
returns to the parent/base artifact. The image identity, grants, consumer WIT
and host-owned handler state are preserved; guest linear memory is **not**
migrated because the replacement is a new component instance.

What it does not prove: arbitrary function/stack mutation, or that the installed
Neo/Studio `loamd` has #252/#253. The current live-image handler proof remains a
host-owned safe point. A Neo/Studio demo must install a current runtime through
normal installation authority and then exercise `(replace ...)` on the actual
installed image.

### Not in this slice

- enrich / Unibus / proposal / sandbox Calendar or Marbles writes;
- real peer transport, production Marbles divergence repair, or ACL enforcement;
- arbitrary WIT string/list/record arguments in the bootstrap component target;
- a second task type or a general task store;
- any new Rust in `ajmwagar/soil`, any new backend, or any production deploy.
