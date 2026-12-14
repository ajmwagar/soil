# Torrent asset acquisition (`fungos-torrent`)

Status: first working slice, 2026-12-13. Host-side only; no guest world is
wired, no public tracker/DHT is contacted, and no host route or firewall is
changed.

## Scope

`crates/fungos-torrent` implements the typed acquisition surface proposed in
`wit/proposals/soil-content.wit` (`acquisition`). It accepts a `.torrent` or a
magnet, downloads from explicit/local peers, verifies every piece, verifies the
whole file's BLAKE3 `ContentId`, and registers the result in `fungos-vfs`.

Deliberately narrow in this slice:

- Single-file torrents. Multi-file torrents are rejected with `unsupported`
  rather than registered incorrectly.
- Explicit peers (`x.pe` or `AcquisitionOptions::peers`). Tracker URLs and
  torrent announces are preserved in provenance but not contacted. DHT, PEX,
  web seeds, public seeding and RSS are out of scope.
- `libtorrent` is not used. The peer wire, BEP 9/10 metadata exchange and piece
  verification are small enough to keep in Rust without a C++ build, which
  also keeps the memory/disk budget bounded.
- The VFS registrar reads the verified staged file into memory for the existing
  `Vfs::put` API. That is acceptable for the tested small assets; large-asset
  registration needs a streaming VFS ingest API in a later slice.

## Typed operations

Rust (`AcquisitionManager`) and the proposed WIT have the same shape:

| Operation | Rust | WIT |
| --- | --- | --- |
| Add `.torrent` | `add_torrent(bytes, options)` | `add-torrent` |
| Add magnet | `add_magnet(uri, options)` | `add-magnet` |
| Status | `status(id)`, `list()` | `status`, `statuses` |
| Start bounded work | `start(id)`, `start_pending()` | `start`, `start-pending` |
| Pause / resume | `pause(id)`, `resume(id)` | `pause`, `resume` |
| Cancel | `cancel(id)` | `cancel` |

`ManagerConfig::max_active` is the hard active-job cap. `start_pending` never
exceeds it; `start` returns `Capacity` when full. Per-job peer connections are
also capped (`max_peers`).

## Verification and partial state

1. Parse the torrent/magnet and retain the raw `info` bytes. The info hash is
   SHA-1 over those bytes, never a re-encoding.
2. For a magnet, fetch metadata over `ut_metadata` from a peer, then require
   `SHA1(metadata) == info_hash` before parsing any field.
3. For each piece, require the peer block length and `SHA1(piece)` to match.
   A corrupt piece drops that peer and retries another; it is never written.
4. Journal the verified-piece bitmap and downloaded byte count after each
   piece (`state.json`), atomically. On resume, every claimed piece is rehashed
   from the staging file before it is trusted.
5. After all pieces, stream the staged file through BLAKE3 and compare to the
   optional expected `ContentId`.
6. Register through `ContentRegistrar`. `VfsRegistrar` rechecks the staged
   bytes, writes the VFS namespace entry, and refuses if the VFS id differs.
7. Only then is the status `complete`. Staging bytes and partial state are
   removed; the provenance sidecar remains.

Pause retains verified pieces and the journal. Cancel removes staged bytes and
partial state. A failed job also keeps partial state so the same info hash can
be re-added without discarding verified pieces.

## Egress profiles and fail-closed behavior

`TransportProfile::Direct` uses the host route.

`TransportProfile::Protected` names a tunnel interface, its local address and a
label. Before any metadata, staging, tracker or peer operation:

- the interface must exist and be up (`getifaddrs` on Unix), and
- it must still own the configured local address.

Every peer socket is then bound to that address. If the tunnel is absent, down,
or no longer owns the address, the job fails. There is no direct fallback and no
alternate route. Verification is repeated for every peer connect, so tunnel loss
mid-job stops the next connect rather than continuing unprotected.

Tests use `FixtureTunnel` to simulate tunnel loss. The fixture never edits a
host route, firewall or interface; it only answers whether the simulated tunnel
is up. Production uses `SystemTunnelProbe`.

## Source-aware durability

`SourceProvenance` travels with status and is written to `provenance.json`.
It records source kind (torrent file/magnet), info hash, trackers, peers,
licence, D0-D4 durability class, independent-source count, optional seeders,
source health, verified content id, VFS path and the partial-state path. A
completed job keeps the sidecar after staging is removed.

Durability is caller-supplied; this adapter does not invent availability claims
or auto-promote/demote pinned assets. A later placement/replication policy can
consume the same fields.

## Tests

Run the focused suite:

```bash
cargo test -p fungos-torrent --offline
cargo test -p fungos-torrent --features vfs --offline
cargo test -p soil-abi --test soil_content_proposal --offline
```

Covered with a self-created payload and local peer processes:

- `.torrent` download, piece verification, whole-file `ContentId`, registration
  with a recording registrar;
- magnet metadata exchange from a local peer (`ut_metadata`), then download;
- pause keeps verified pieces and journals state; resume finishes;
- cancel removes partial staging and leaves the registrar empty;
- bounded active-job concurrency (`max_active = 1`, second job stays queued);
- protected profile fails closed when the fixture tunnel is absent (zero peer
  accepts, no registrar call), stops mid-download when the tunnel is lost, and
  completes when it is up;
- real `VfsRegistrar` writes a VFS namespace entry whose id equals the verified
  `ContentId`.

No bulk download, no paid resource, no ACL change and no global host route or
firewall mutation was performed.
