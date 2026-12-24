# Spore Store resolver (Soil-first)

Status: **pure Soil catalog/desired-set selection. No installer or trust code.**

This is the first Soil-first move for the Spore Store. It replaces the Rust
`soil-store::desired` decision layer that PR #60 prototyped, but keeps the
legacy Rust PR and its tests as behavioral reference. It does **not** replace
the Rust Store, Launcher, package verifier or Loam installer.

## Boundary

```text
package manifest     spore.toml + spore.lock        immutable package identity
signed catalog       existing Store index JSON      publisher/operator trust
desired set          host/fleet policy              exact revision per device
observed install     Loam install state             what is actually present
```

The wire format is the existing Store index. No new index schema, signature
scheme, trust root, catalog or scheduler is introduced.

## Pure functions

`std/soil/spore_store.soil`:

- `spore-store/catalog` applies `add|update|yank` ordering and removes entries
  whose publisher key is revoked in the verified index.
- `spore-store/resolve` takes `(desired index verified)`.
- If `verified` is false, the result is `unverified-metadata`; unverified
  metadata is never authority.
- Source mismatch, duplicate selectors, missing device, wrong digest, wrong
  device and version disagreement have named results/skips.
- No host call, no network, no package read, no install.

Ports the PR #60 cases:

| Case | Soil test |
|---|---|
| exact digest + device eligibility | `test/spore-store-exact-digest-and-device` |
| source mismatch | `test/spore-store-source-mismatch` |
| duplicate selector | `test/spore-store-duplicate-selector` |
| yanked/unlisted | `test/spore-store-yanked-is-not-installable` |
| digest is identity | `test/spore-store-digest-is-identity` |

Additional parity:

| Case | Soil test |
|---|---|
| revoked publisher key removed from catalog | `test/spore-store-revoked-key-is-not-catalog` |
| unverified metadata never authority | `test/spore-store-unverified-metadata-is-never-authority` |

Run one test with the existing host-free harness:

```sh
SOIL_WASM=/path/to/soil-wasm.wasm \
SOIL_TEST=test/spore-store-exact-digest-and-device \
wasmtime run --dir . --env SOIL_TEST "$SOIL_WASM" \
  --prelude core/prelude.soil --call main \
  std/soil/spore_store.soil tests/spore-store.soil tools/test/run-one.soil
```

## Existing Launcher / Store path

- Launcher UI: `fungOS/spores/spores/launcher/ui/launcher.lua`
- Launcher host contract: `soil:spore/catalog` (Rust module still present)
- Store UI: `fungOS/spores/spores/store/ui/store.lua`
- Store browser/GPUI surfaces: `web/index.html`, `module.wasm`
- Store tests: `spores/store/tests/ui_fixture.lua`
- Store composition: `spores/store/tools/compose_store.lua`
- Store explicitly denies `soil:spore.install`; install is host authority.

These are **not** pure Soil yet. The view is Lua; the module/host and install
path are Rust/native. Replacing them is a separate migration.

## Exact missing host primitive

Canonical zero-Rust Soil master has no WIT that exposes:

1. a **verified** Store index (native verification of operator delegation,
   publisher entry signatures, checkpoint root/forks and revocation); or
2. an **install exact digest** operation that stages through Loam's existing
   verifier/installer without `--allow-unsigned-dev`.

So pure Soil accepts `verified` as an input and stops at selection. It cannot
and must not shell out to install or invent signature assurance.

Proposed minimal typed host primitive, for the native owner to review — not
implemented here and not a new engine:

```text
interface spore-store-host {
  ;; Return a catalog only after native verification. A refusal is typed.
  verified-catalog: func(source: string, checkpoint: option<string>)
    -> result<catalog, error>;

  ;; Stage one exact package digest through the existing native verifier and
  ;; Loam installer. A grant/consent check is inside the host, not this call.
  install-exact: func(spore-id: string, digest: string)
    -> result<install-receipt, error>;
}
```

Until that exists, the pure resolver is the safe Soil-side increment. It is a
selection over a host-verified catalog, not an installation capability.

## Next authorized VFS/Iroh fixture

Use the existing VFS sync/peer-session path, not a new transport:

1. Two disposable local stores, each with an authorized peer identity.
2. Exchange only the signed Store index/checkpoint bytes over the existing
   VFS/Iroh or Unibus peer session.
3. Verify the index with the native operator key.
4. Resolve a desktop desired set to one exact digest.
5. Do **not** fetch the package for a phone or an unverified node.
6. Stage only on the authorized desktop into a disposable Loam root and compare
   `package_digest` with the selected digest.

The missing piece for an actual run is a native `verified-catalog` /
`install-exact` entry point; the VFS/Iroh carrier already exists.
