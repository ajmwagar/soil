# Soil v0.0.2 release receipt — 2026-12-19

Status: **published**; checksummed source/compiler release, not a signed native
binary or OTA release.

## Release

- Tag: `v0.0.2` (annotated)
- Commit: `48015bca7af373f4a02026ff864f3404b36ee012`
- URL: https://github.com/ajmwagar/soil/releases/tag/v0.0.2
- Fixed point: stage 3 = stage 4 =
  `aa1f2b5b6604514874f3c55da8aade3bb639b50eb17739ccabcc014a705774a6`
- Receipt status: `fixed-point`

## Assets

| Asset | SHA-256 |
|---|---|
| `soil-compiler-v0.0.2.tar.gz` | `3e50130630e95563b8a40968e5be17dae08db0b1058c89ffd84fdba3859ae6c2` |
| `soil-core-v0.0.2.tar.gz` | `e937536d1412923cecbe83b6b029df0cc64ea68f8a1ede87e919122a5467d1bf` |
| `soil-tend-v0.0.2.tar.gz` | `35f411dda8c4ea433974b36b3d183dda60dd7c6897b859f6d50145e48a314a00` |

Also published: `RELEASE.json` and `SHA256SUMS` (verify with
`shasum -a 256 -c SHA256SUMS`).

## Qualification

- `scripts/selfhost-stage3-receipt.sh` -> `status: ok`
- `scripts/selfhost-stage4-receipt.sh` -> `status: fixed-point`
- `scripts/test-selfhost-objects.sh` -> `selfhost-objects: ok`
- `scripts/test-wit-export.sh` -> pass
- `scripts/test-wit-export-records.sh` -> `wit-export-records: ok`
- Extracted `soil-compiler-v0.0.2.wasm` validated with `wasm-tools`; it compiled
  `tests/operators.soil` to a valid Wasm module (`efc614b155bc3d59cb31873527573845c48c80b7cb02c9a8cb814657bf4e4d8a`).

## Source of the included work

- Fixed-point self-hosting: `compiler/core.soil`, `compiler/runtime.soil`,
  `scripts/selfhost-stage3-receipt.sh`, `scripts/selfhost-stage4-receipt.sh`.
- WIT lowering and canonical ABI: `compiler/core.soil`, `compiler/*-main.soil`,
  `scripts/test-wit-export*.sh`, `scripts/test-component-*.sh`,
  `tools/witgen/`, Tend build lowering in `tools/tend/build.soil`.
- `soil-c` and compiling: `ajmwagar/soil-rust` master
  `01a9b8b143f685e8babe5258ac56e6a5adb1b794` (`soil-c --selfhost`).
- Live REPL: `core/repl.soil`, `tools/repl/main.soil`, `site/repl*.js`, and
  `tend run` / `tend repl` on one editable Loam live image.

## Rollback

Prior tags `v0.0.1`, `v0.1.0`, and `v0.1.0-soil96t9.1` remain unchanged. No
installed system binary, production service, or OTA channel was replaced.
