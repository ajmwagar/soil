# Desired Spore sets and metadata-only fleet sync

Status: **selection resolver only. No install or sync engine.**

This is the bounded follow-up to the existing Spore Store work
(`mycelium-6sm2`). It adds the missing distinction between a signed catalog and
an owner-authorized desired set without adding a second catalog, scheduler or
privilege path.

## Four separate facts

```text
package manifest     spore.toml + spore.lock        identity of immutable bytes
catalog              soil-store Index               signed publisher/release metadata
desired set          DesiredSet                     owner policy for one device
observed install     Loam install state             what is actually on disk
```

Only the catalog is signed by the store/publisher chain in this slice. The
desired set is a local/fleet policy selection supplied by an already-authorized
host path. It is not a grant, not a consent record, and not an install command.

## Desired set

```json
{
  "schema": 1,
  "source": "fungos",
  "device": "desktop",
  "packages": [
    {
      "spore_id": "dev.fungos.markdown",
      "version": "0.2.0",
      "digest": "<exact spore.lock sha256>"
    }
  ]
}
```

`digest` is the identity. `version` is an optional consistency check; a version
range is not accepted.

Resolution:

```text
verified Index -> catalog()
  + desired exact digest
  + device class match
  -> BTreeMap<spore_id, Entry> + named skips
```

Skips are explicit: `not_in_catalog`, `digest_mismatch`, `wrong_device`,
`version_mismatch`.

The resolver performs no network access, no signature verification and no
installation. A caller must pass an index it has already verified with
`Index::verify`. Loam's installer remains the trusted native verifier/installer.

## Metadata-only sync

The signed `Index` is already content-addressed and append-only. Metadata sync
can move the index/checkpoint and entries only:

```text
peer checkpoint seq -> fetch after=<seq> -> verify root/signatures -> merge entries
```

No package tar is fetched until a desired set names the exact digest and the
device is eligible. A catalog sync never:

- installs a Spore;
- grants a capability;
- approves a publisher;
- changes the desired set;
- hydrates packages on an unauthorized device.

The current tree has no fleet metadata transport for Spore Store indexes. That
is a missing primitive, not something this increment invents. The existing VFS /
Iroh and signed-grant paths are the intended carriers.

## Offline / idempotency / conflicts

The index is an append-only log with a checkpoint root. Replaying an index is
idempotent by `(source, seq, root)`. A fork or truncated log is detected by the
checkpoint root, not by last-write-wins.

A desired set is a set of exact digests, so applying it repeatedly is
idempotent. A version conflict is a digest disagreement, not a string version
choice:

- desired digest not in catalog -> skip `digest_mismatch`;
- catalog offers a newer digest but the owner pinned an older one -> keep the
  pin; it is not an automatic downgrade;
- yanked/revoked entry -> absent from `catalog()` and skipped;
- offline peer -> keep the last verified index and desired set; do not fetch
  packages.

Rollback is a new desired selection naming the previous digest. It is not a
privileged downgrade path and still requires the existing Loam install and
consent checks.

## Missing primitives

Report these rather than inventing assurance:

- **Channel is not in the Spore Store index.** A desired set cannot prove a
  channel from the current entry payload. Do not add an unsigned `channel` field
  that looks authenticated. Use separate sources or a future signed extension.
- **No signed desired-set document exists.** The desired set is host policy.
  Owner authorization remains the existing signed grant/consent path.
- **No Spore Store metadata transport is implemented here.** The index format is
  syncable; the fleet carrier is not part of this slice.
- **No health/observed-state join exists in `soil-store`.** Loam's install state
  is the observed revision; health is a separate host concern.
- **No package hydration gate is implemented here.** The resolver returns
  candidates only. Loam install remains the gate.

## Next compatible increment

1. Add a read-only `soil-store desired` command that emits the resolved set and
   skips as JSON.
2. Add a metadata-only sync fixture over two local index files; verify
   checkpoint forks and exact digest resolution.
3. Add a disposable Loam install fixture that stages only a resolved digest.
4. Only then decide whether a signed desired-set envelope is needed, using the
   existing authority/consent records rather than a new key hierarchy.
