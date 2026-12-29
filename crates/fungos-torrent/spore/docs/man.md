# acquisition

An installable Soil Spore for explicit, bounded torrent/magnet acquisition.

A magnet URI is never fetched because a model or view merely recognized the
text. The only fetch path is an explicit `acquisition_add` MCP action (or the
sidecar `add` operation) carrying:

- `magnet_uri`
- `profile` (`direct`, `protected`, or `vpn` with explicit `vpn_profile` and a configured host provider)
- `durability` (`d0`..`d4`)

The action dedupes by infohash against the persistent queue, enqueues the job,
and wakes one bounded worker daemon for the state root. Status and list read the
durable journal. Pause and resume retain verified pieces; cancel removes partial
staging. Bytes become `complete` only after every piece SHA-1, the whole-stream
BLAKE3 ContentId, and verified VFS registration. Large files use bounded
streaming VFS ingest.

Protected profiles fail closed when the named tunnel interface/address is
absent or moves; there is no direct fallback. The queue daemon enforces one
active worker pool per state root with the configured active-job bound.

Default state lives under `~/.local/share/fungos/acquisition` and the dedicated
VFS root under its `vfs/` child. Model bulk acquisition remains off until an
inventory/quota decision and explicit source selection.

## Seeding and metrics

Seeding is never automatic. `acquisition_seed_start` (sidecar `seed_start`)
seeds a held torrent from a link-farm staging view (`source_root` holds the
torrent's files at their torrent-relative paths; `.pad/*` is synthesized
zeros, dotfiles excluded, zero new disk bytes). Policy is fail-closed:
license allowlist (MIT, Apache-2.0, CC0-1.0, CC-BY-4.0, BSD-2/3-Clause),
terms-gated content refused, `egress` must be labelled `clearnet-explicit`,
max 4 seeders, 20 Mbit/s aggregate / 10 Mbit/s per torrent upload caps,
32 peers, choking with optimistic unchoke, BEP 9/10 `ut_metadata` serve,
tracker announce with `left=0`, inference auto-pause hook
(`ACQUISITION_INFERENCE_PROBE_URL` / `ACQUISITION_SEED_AUTOPAUSE_FILE`),
disk hard stop (default 85%), and a 7-day / 500 GB review budget that
auto-pauses. `seed_pause` drops peers to 0; `seed_stop` returns the
aggregate receipt. No peer address is retained in receipts or metrics.

The daemon exports `GET /metrics` (default `127.0.0.1:39094`,
`ACQUISITION_METRICS_ADDR`, `off` disables) with exactly:
`fungos_torrent_download_bytes_total`, `fungos_torrent_upload_bytes_total`,
`fungos_torrent_peers_connected`, `acquisition_jobs{state}`,
`acquisition_seeding`, and `acquisition_egress_bytes_total{profile}`.
Publish a `soil:metrics` lease (`acquisition-metrics.<node>`) pointing at
the endpoint so Prometheus discovery scrapes it; see the seed-build
receipts for the exact lease spec.
