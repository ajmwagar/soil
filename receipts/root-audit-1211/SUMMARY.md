# VFS root audit and safe reclamation

Generated: 2026-12-12T08:23:13Z

## Root audit counts

| node | index entries | unique roots | DB roots | materialized | live | candidates | missing |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| agora-one | 844 | 844 | 355 | 41 | 15 | 88 | 485 |
| batty | 22 | 22 | 6 | 2 | 0 | 1 | 16 |
| pris | 288 | 288 | 26 | 6 | 3 | 8 | 262 |
| studio | unknown | unknown | unknown | unknown | unknown | unknown | unknown |

## Reclamation result

- metadata-only disposable roots reclaimed: **88**
- failed: **0**
- deleted CAS objects: **0**
- root DB bytes removed: **15458304**
- canonical metadata backup logical bytes: **16244736**
- net metadata bytes: **786432**
- per-root measured available delta sum: **15699968**
- stale root-index entries after reclamation: **89**
- materialized disposable roots reclaimed: **0**
- unknown roots reclaimed: **0**

Free-space note: `/tmp` available increased by 12,578,816 bytes. The `/` filesystem available decreased during the same window because of concurrent fleet writes; the per-root measured delta sums to 15,699,968 bytes. Root metadata was preserved in canonical VFS, so the net metadata footprint is approximately +786,432 bytes; no CAS object was deleted.

## Remaining blockers

- Batty: 1 disposable metadata candidates remain; no local canonical metadata backup path used.
- Pris: 8 disposable metadata candidates remain; no local canonical metadata backup path used.
- Studio: unreachable; APFS expected; all allocation unknown.
- 43 materialized Agora roots were not reclaimed; their content needs a verified backup/ingest first.
- 208 unknown-unrecoverable roots were not touched.
- 574 root-index entries are stale/missing pointers; they are not CAS objects and were left intact.
- No confirmed bulk replica of the canonical VFS exists, so worktree reclamation remains blocked.

## Areweyet projection

`areweyet-storage-system.json` is an Input.systems fragment for the existing mycelium-yet projection. It uses `vfs://projections/storage-accounting/1211/latest.json` as its source and keeps Studio/shared attribution explicit as unknown.

The existing mycelium-yet input and capture.sh were updated locally in commit `aae8c6a` on branch `feat/areweyet-storage-1212`. Landing is blocked because `mycelium-linux/spores` denies publickey and has no canonical GitMyc refs; patch and `BLOCKER.md` are under `areweyet/`; the full bundle remains in the external artifact.

## Receipts

- `agora-before.json.gz`, `agora-after2.json.gz`, `agora-final.json.gz`
- `batty.json.gz`, `pris.json.gz`
- `df-before2.txt`, `df-after2.txt`, `allowlist.txt`
- `reclaim-summary.json`, `areweyet-storage-system.json`
- `agora-storage-after-root.json.gz`
