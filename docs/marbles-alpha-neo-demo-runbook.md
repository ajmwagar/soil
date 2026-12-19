# Marbles Alpha Neo/Studio demo runbook

Status: **staged, not executed**. The demo prerequisites are not green on the
installed hosts. This runbook contains no production or shared-book command and
must not be run until the gates below are recorded.

## Gate 0 — merged Alpha

- PR `ajmwagar/soil#64`, exact merged commit and CI `canonical-soil` + `smoke`.
- Independent head-bound review recorded.
- Canonical purity and the known boundaries remain unchanged.

## Gate 1 — current Loam runtime

Minimum runtime: Loam with merged #252 and #253.

| host | current state | gate |
|---|---|---|
| Studio | `loam` 2026-12-05 15:05, `loamd` 17:18; predates #252/#253 | install current signed release through normal authority |
| Neo | installed `loam` 2026-11-26, `loamd` 2026-11-23; stale | install the same current release |

No production daemon restart is part of this runbook. The demo uses a separate
image id, isolated VFS/Records roots and loopback-only sync.

## Gate 2 — released Tend-built provider/consumer

The demo requires **installed** provider and consumer artifacts, not a local
source build.

Current facts:

- Neo has a Tend-built Marbles CLI source artifact at
  `~/src/soil/spores/marbles` (`module.wasm` SHA-256
  `26b2c1242e0563e80ce1f6c66a81099403e36ec77f2b8bebacc78f1fdca309e9`), but it
  is not installed.
- Neo's installed `marbles-records` package is a records-backed CLI, not the
  Alpha facade provider.
- Tend `build` currently refuses `host-call` to typed WIT imports. The Alpha
  provider imports `soil:records`; therefore the Tend-built pair cannot be
  claimed until a released Tend build with that lowering exists.
- Studio has neither the Alpha provider nor the Marbles UI/consumer installed.

Required before execution:

```text
released provider package: exports marbles:facade/facets@0.1.0
released consumer package: imports the facade, exports probe/wasi:cli
both: installed under the normal Spore roots with exact lock/digest readback
```

If the released Tend pair is not available, stop here. Do not substitute a
synthetic anycast, a hand-composed runtime, or a non-Tend local build and call it
the demo.

## Gate 3 — isolated records and transport

Use disposable roots and a disposable book:

```text
studio records: $DEMO/studio-records
neo records:    $DEMO/neo-records
book:           demo/soil-alpha
collection:     tasks
ids:            task/soil-alpha
```

Run the existing `scripts/test-marbles-alpha-sync.sh` first, then a peer demo
through the same released `soil-sync-host` transport. Record exact task id,
schema, body, revision, `updated_hlc`, origin and tombstone on both sides.
No production book, no personal book, no destructive replay.

## Gate 4 — VFS and Theseus

1. Put a derived readback receipt under `fpl/artifacts/...` (not `personal/`).
2. Stat/read back the same content id on both devices.
3. Attach the native Theseus image to the isolated desktop; record attach and
   detach identity/generation.
4. Start the released provider/consumer image with an isolated context.

## Gate 5 — compiled Soil artifact replacement

On current Loam only, after the image is running:

```sh
loamd image eval demo '(call)' --actor demo@example.invalid --socket SOCK
loamd image eval demo '(patch record-count 7)' \
  --actor demo@example.invalid --expect 1 --socket SOCK
loamd image eval demo '(replace /path/replacement.wasm SHA256)' \
  --actor demo@example.invalid --expect 2 --socket SOCK
loamd image eval demo '(call)' --actor demo@example.invalid --socket SOCK
```

Then restart and verify replay selects the replacement; roll back and verify the
base artifact returns. Preserve the task record and exact revision. The
replacement is a new component instance; guest linear memory is not migrated.
Do not describe it as function/stack mutation.

## Current blockers

- Alpha PR review is not recorded.
- Current Loam #252/#253 is not installed on either host.
- No released installed Tend-built Alpha provider/consumer pair.
- Neo free space is ~15 GiB; a current runtime install must not consume the
  remaining headroom without an explicit disk plan.
- `workspace-alpha-scribe-recovery` and Scribe work are a separate lane and do
  not block this demo, but they must not be displaced.
