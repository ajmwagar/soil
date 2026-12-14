# Relocated Rust provider sources (canonical soil policy)

Canonical `ajmwagar/soil` is the language/spec tree and must not track Rust/Cargo
(enforced by `scripts/check-no-rust.sh`). The Rust provider *build* sources that were
previously tracked here are build-only; the runtime ships the committed `module.wasm`
and prebuilt sidecars, so their removal does not change runtime behavior or the release
artifacts.

Relocated from this release (`6083e6ae6fa66b3bb4bac00678f5964f7260be54`) into the native
provider repository `ajmwagar/soil-rust` under `providers/` (PR opened for the provider
owner; no duplicate repo or runtime):

| Removed from canonical soil | Destination (soil-rust) | Pin |
| --- | --- | --- |
| `spores/engineering-native/{adapter,consumer,sidecar}` | `providers/engineering-native/` | source commit `6083e6ae6…`; Tend/Transmog pinned per each crate `Cargo.lock` |
| `spores/engineering-soil` | `providers/engineering-soil/` | `soil-lang` path dep to be pinned to a soil-rust commit |
| `spores/symengine-math/{adapter,consumer}` | `providers/symengine-math/` | per-crate `Cargo.lock` |
| `artifacts/journals-transmog-enclosure-1212/build` | `providers/journals-transmog-enclosure/` | build scratch; regenerated from Transmog export |
| `artifacts/journals-transmog-provider-1213/soil-provider` | `providers/journals-transmog-soil-provider/` | build scratch; regenerated |

Provenance: the exact bytes remain retrievable from this commit's history and the
`soil-v0.1.0-soil96t9.1.bundle` (sha256 `99d8fbd9…`). Reproducible builds for the
engineering/symbolic providers run from the provider repo, not from canonical soil.
