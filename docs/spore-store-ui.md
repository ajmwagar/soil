# Soil-native Launcher / Store surface

Status: **read-only Soil UI slice. Lua is retired as application logic.**

The legacy Lua Launcher/Store are preserved as behavioral reference, not as a
parallel runtime:

- `fungOS/spores/spores/launcher/ui/launcher.lua`
- `fungOS/spores/spores/launcher/ui/API.md`
- `fungOS/spores/spores/store/ui/store.lua`
- `fungOS/spores/spores/store/tests/ui_fixture.lua`
- `fungOS/spores/spores/store/tools/compose_store.lua`
- `fungOS/spores/spores/store/web/index.html`

They are not extended. New application logic is Soil. No JavaScript, TypeScript,
Lua, or Python application runtime is introduced. Existing static web assets are
reference only; this slice renders HTML from `core/ui.soil`.

## What exists

`examples/spore-store/ui.soil`:

- merges a **native-verified** Store index with Loam `status --json` installs;
- computes `current`, `update`, `available`, and `installed-only`;
- searches id/version/digest;
- selects one exact row and renders its digest/generation;
- renders a Store page and a Launcher page from the same rows;
- has no install action. Install is a native host decision.

`examples/spore-store/ui.soil` is loaded by the host-free test harness and
rendered through `core/ui.soil` (`render-page`/`render-html`). It does not call
`soil:*`.

## Tests

`tests/spore-store-ui.soil`:

| Test | Proves |
|---|---|
| `test/spore-store-ui-catalog-installed-parity` | catalog and installed generation merge, all four states |
| `test/spore-store-ui-search-and-selection` | search narrows rows; selection holds exact id |
| `test/spore-store-ui-renders-store-and-detail` | actual HTML contains store/detail; no install action |
| `test/spore-store-ui-launcher-only-installed` | Launcher shows installed rows only |
| `test/spore-store-ui-install-is-not-a-soil-action` | install action is a no-op; no UI install authority |

Run one:

```sh
SOIL_WASM=/path/to/soil-wasm.wasm \
SOIL_TEST=test/spore-store-ui-renders-store-and-detail \
wasmtime run --dir . --env SOIL_TEST "$SOIL_WASM" \
  --prelude core/prelude.soil --call main \
  core/ui.soil std/soil/spore_store.soil examples/spore-store/ui.soil \
  tests/spore-store-ui.soil tools/test/run-one.soil
```

## Missing host contract

Canonical zero-Rust Soil has no WIT for `soil:spore` catalog, launch, verify or
install. The legacy Store/Launcher path used a Rust host and `soil:spore`; the
Store explicitly denied `soil:spore.install`.

This slice therefore accepts:

```text
catalog = a Store index already verified by the native trust owner
status  = loam status --json (installed revision/generation)
```

It cannot:

- read the Store index from a peer;
- verify signatures;
- launch a Spore;
- install or roll back a package.

The minimal typed host surface remains for the native owner to review; it is
not implemented here:

```text
verified-catalog(source, checkpoint?) -> result<catalog, error>
install-exact(spore-id, digest)       -> result<install-receipt, error>
launch(spore-id, surface)             -> result<launch-receipt, error>
```

The first two are the Store gap already documented in
[`spore-store-resolver.md`](spore-store-resolver.md). `launch` is the Launcher
gap. None of them grants authority from a manifest or a catalog.

## Next increments

1. Native `verified-catalog` host call; Soil consumes it instead of a fixture.
2. Native `install-exact` through Loam verification; typed consent/grants inside
   the host.
3. Native `launch` for installed packages; Soil selects and never executes.
4. Metadata-only VFS/Iroh fixture for the verified catalog.
5. Only after those: parity retirement of the Lua view files. Preserve them
   until then.

## Licensing / provenance

New Soil files are `MIT OR Apache-2.0`. The legacy Lua/Spore sources remain under
their existing licenses and are unchanged. No publication-plan or patch
provenance change is made here.
