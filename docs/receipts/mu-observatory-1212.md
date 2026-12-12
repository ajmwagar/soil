# Mu Observatory first views — 2026-12-12

Status: **delivered locally for the release lane; not pushed by this agent.**
Base: `bc9883e` (integrated Tend/Journals release). No broad restart, no service
reconfiguration, no auth bypass, no synthetic production samples.

## Recovery and ownership

- Prior session `def40c81-13e7-4209-a0ad-760749d32336`
  (`mu-observatory-recovery`) was absent from the authorized list; its local
  transcript and create script still exist. It did not produce a delivery.
- The existing draft worktree was `/home/ajmwagar/work/mu-integrated-observatory-1211`.
  Its live owner lane (`06f6649a…`, PID 1230408) committed the nine intended
  governance paths as `fc2ed7f`; this delivery did not edit that dirty tree.
- Canonical tasks `mycelium-program-azar`, `mycelium-program-fsk2` and
  `mycelium-program-57sm` were open under epic `devex-integrated-mu-apps` with
  expired agent claims. This lane claimed them; no other live worker held them.
- Recovered `fc2ed7f` and rebased its metrics/observatory packages onto
  `bc9883e` as `90b1e49`, regenerating the Tend lock/context rather than
  cherry-picking stale generated files.
- Delivery commit: `8f150d9` (branch `feat/mu-observatory-delivery-1212`,
  worktree `/home/ajmwagar/work/mu-observatory-delivery-1212`).

## What landed

### Project Analytics

- `integrations/jupyter/journals/ProjectAnalytics.ipynb`: canonical Marbles KPI
  table, status bars, remaining open-issues line, daily buckets, recent rows,
  provenance table and a typed reactive window control.
- Source is `FUNGOS_RECORDS_BOOK=fpl/avery/marbles mb list --all --json`
  (`fpl/avery/marbles`); snapshot at `data/observatory/project-analytics.json`.
- Snapshot: **113 issues** in `mycelium-program`, **75 not closed**, **38
  closed**. Reopen history is explicitly absent from canonical records and is
  reported as a coverage gap.
- The image runtime used for this proof grants `soil:records` but is the
  existing standalone core/image runtime, whose `soil-wasm` host only grants
  WASI. Therefore the notebook uses the canonical Marbles snapshot projection,
  not a fabricated in-image records read. The records-backed
  `observatory/project-report` remains available for a host that grants
  `soil:records`.

### Fleet Observatory

- `integrations/jupyter/journals/FleetObservatory.ipynb`: per-source status
  table, observed-series bars and typed series table.
- Bounded query only: `sum(up)`. Captured responses keep the exact HTTP status
  and body in `data/observatory/fleet-snapshots.json`.
- `https://prom.fpl.dev` returned **302** without an authorized SSO session:
  rendered as **denied**, no redirects followed.
- Host-managed loopback Prometheus (`127.0.0.1:39091`) returned **200** with an
  empty vector: rendered as **missing / 0 series**, not as zero traffic.
- No token, cookie, password, redirect target or production series is embedded.

### Reusable packages

- `packages/metrics/lib/metrics.soil`: adds the pure `metrics/parse-body` and
  `metrics/parse-snapshot` seam; live fetch still uses the host-mediated
  `soil:http/fetch` path.
- `packages/observatory/lib/observatory.soil`: adds snapshot Project Analytics,
  complete/missing Fleet views, and a combined source/series bundle. No second
  registry, telemetry pipeline or notebook-local statistics helper.
- `scripts/capture-observatory-snapshots.sh`: bounded, reproducible capture of
  canonical Marbles and the two PromQL sources.
- Tests: `tests/obs-snapshot-test.soil`, `tests/metrics-snapshot-test.soil`,
  plus the existing Tend context test.

## Qualified runtime and the old `int` discrepancy

The previous REPL `int` failure is resolved by using the existing qualified
native-digest runtime, not by adding an interpreter:

```text
wasmtime 48.0.11
soil-wasm sha256 f3ef98c50eacacfee7f0d4fbfd39ed012f1de438048bd15277c6c3c1d626db2c
(int 3.9)  -> 3
(int -3.9) -> -3
```

Tend resolution with that runtime:

```text
tend.lock.json sha256 10938c7b57f3d07453d03bfbe80432b28050726ac80d8f42a306d247c798d433
tend.context.soil -> 15 sources, 3 packages
lock --check PASS, context --check PASS
scripts/test-tend-native-digest.sh PASS
```

## Live browser qualification

Isolated authenticated JupyterLab at `127.0.0.1:8899`, kernel
`soil-observatory-1212`, image `journals-obs-1212`, workspace copies
`_repro/ProjectAnalytics-iso-1212.ipynb` and
`_repro/FleetObservatory-iso-1212.ipynb`.

```text
Project Analytics: 2 Mu cards, 1 typed control, 0 cell errors
Fleet Observatory: 1 Mu card, 0 controls, 0 cell errors
```

Actual full-size browser screenshots (1440×1400):

| view | path | content id | sha256 |
|---|---|---|---|
| project light | `artifacts/transcripts/mu-observatory-1212/project-analytics-light.png` | `blake3:c2cf4d591ba7e9067ffaa79c6f9b079629324b26c71d9fb9b3eb29fd168281c4` | `1df491a3b34a92c114fe9bff61c6673b35725073682e12b25b6ec21f89f790c7` |
| project dark | `artifacts/transcripts/mu-observatory-1212/project-analytics-dark.png` | `blake3:fa2b98c0fc252ccd633c06c1b9c3a74176a2ed461c6856f9fddc8e736e488191` | `69344f913fc66a2bbec8ef042595bbb92c2db98d77f501a1216ffd9bb0ef633e` |
| fleet light | `artifacts/transcripts/mu-observatory-1212/fleet-observatory-light.png` | `blake3:b6619a27e2ea020212bb909fb1c1f6dbd726b6aee185b3258b1714e418e8154c` | `2aa3bb8579af68e57717cdfb6939e2b5a9592625548b5b9b9e922fac111aa16d` |
| fleet dark | `artifacts/transcripts/mu-observatory-1212/fleet-observatory-dark.png` | `blake3:868582dafec49670a389ace76946178b9a84bb483720d1d3b8f4900ee6d64f9d` | `1e2aee5fca127fffdf40d9fa192de769e7354d3f87ba7040f748201e9f4f83c6` |

Manifest (FPL Desktop VFS):

```text
path: artifacts/transcripts/mu-observatory-1212/attachments.json
content id: blake3:47425bdbb4791b1f88c3266baf1ec5f3b2fc64433f2bb6ca2ae86191328d9eab
size: 5695
schema: mycelium.transcript.attachments.v1
```

MCP retrieval test used a host-signed, 120-second delegation for
`avery@fpl.dev` (no caller-supplied identity headers). All four `vfs_get`
calls returned MCP `image` blocks with matching content id, MIME, size,
dimensions and SHA-256. `transcript_attachments` listed all four.
Verification: `integrations/jupyter/journals/evidence/mu-observatory-1212/mcp-vfs-get-verification.json`
(`all_ok: true`).

## Boundaries / next

- No push/PR from this lane; release coordination is `262ea530…` (live release
  worker) with the branch/commit above.
- No stable `workbench/` deployment is claimed; proof uses isolated workspace
  copies.
- Project Analytics is a canonical Marbles snapshot projection because this
  image runtime does not grant `soil:records` to its guest; refreshing the
  snapshot is an explicit step, not hidden freshness.
- Fleet Observatory currently has one denied SSO source and one healthy but
  targetless loopback source. Enabling a signed `soil:http` image grant or a
  live SSO connector is a separate release/infra step.
- Canvas portability is not claimed in this receipt; the Mu/Present widget
  contract is portable, but no Canvas render was performed.

## Canvas portability check

The existing Canvas canary at `127.0.0.1:8898` is reachable but returned
`{"error":"unauthorized"}` without an authorized SSO session. This lane did not
bypass that identity boundary, so no Canvas render or screenshot is claimed.
The typed Mu/Present contract is the portable surface; the isolated JupyterLab
proof above is the qualified first-view evidence. A later authorized Canvas
session can consume the same specs without a second renderer or data source.
