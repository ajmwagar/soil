# Self-host Stage 3 increment — 2026-12-06

Status: verified increment; Stage 3 is **not complete**.

## Canonical heads

- `ajmwagar/soil` master: `5177f5035b175e0372a032f7455fab93698fc42c`
  (`tests: add Soil provider for Loam native live image (#57)`)
- `ajmwagar/soil-rust` master: `d6007002064fecf251b5a002518608daa9864b71`
  (`Merge pull request #2 from ajmwagar/fix/soil-run-stack`)
- `mycelium-linux/loam` main: `bf4bf7901acf6e1753012e55c077308aa7d72978`
  (`Merge pull request #242 from mycelium-linux/feat/native-consent-bound`)

The canonical soil worktree is based on the fresh soil master head above.
`bootstrap/soil-rust.commit` pins `d6007002064fecf251b5a002518608daa9864b71`.

## Change

- Variadic `str` is lowered in both WAT and binary targets to fixed
  `rt/value->string` / `rt/str2` calls.
- Runtime text/number support: `rt/str2`, `rt/value->string`, `rt/num-string`,
  `rt/json-encode`, `rt/string->bytes`, `rt/string-chars`, `rt/string-join`.
- Object predicates and list helpers: `rt/string?`, `rt/symbol?`,
  `rt/keyword?`, `rt/atom?`, `rt/min`, `rt/max`, `rt/nth`, `rt/drop`.
- Heap objects now carry a high bit tag; `value->string` no longer guesses from
  numeric heap ranges. `string-chars` returns one-character strings,
  `string->bytes` performs UTF-8 encoding, and text `=` lowers to content
  equality (`rt/equal`) while runtime-internal numeric comparisons use `i64.eq`.
- Removed the remaining `map`/`lambda` use from the compiler's own compile path;
  quote/list conversion now uses named recursive helpers.
- `nil` lowers to `i64.const 0` in both targets.
- Added object probes and a reproducible Stage 3 receipt script.

No Rust was added to canonical soil; no Loam code was changed.

## Stage 3 receipt

Command:

```sh
scripts/selfhost-stage3-receipt.sh
```

Result:

```json
{
  "schema": "soil.selfhost.stage3.receipt.v1",
  "status": "blocked",
  "blocker": "macroexpand",
  "exit_code": 1,
  "soil_wasm_sha256": "97959ed1f963c15786ef3c09a01b28cadc4ad991aa9828f94c6c027e4a1cfd4d",
  "runtime_sha256": "372e8062e06cad69b4862371657f1b3adc5ec360365a98b8c62c105194514817",
  "core_sha256": "bf5c41acabd768b3d7d651e31e686319b88dce61c2aac29d113d7419ed78a0e3",
  "output_sha256": "35b27e422cf334f5b4ac3a0e21a69a250d829eb8f7dad885a55fdce1957505c3"
}
```

This advances the prior canonical blocker from `missing index str` to
`missing index macroexpand`. The output hash is stable because the blocked
output is only the missing-index diagnostic prefix; the source hashes above are
the identity that changed. It is not a fixed point and does not claim Stage 3 or
Stage 4 completion.

## Tests

- `SOIL_WASM=$HOME/.local/share/soil/current/bin/soil-wasm.wasm scripts/run-core-tests.sh`:
  `203 passed, 0 failed, 0 skipped`.
- `scripts/test-selfhost-objects.sh`: `37/37` probes pass.
- selfhost compiler tests (`compiler/core.soil tests/selfhost.soil tests/selfhost-main.soil`):
  `true`.
- `scripts/test-wit-export.sh`: pass.
- `scripts/test-wit-export-records.sh`: pass.
- `scripts/test-component-abi.sh`: option/result/variant probes pass.

## Provenance / blockers

- Installed bootstrap `soil-wasm.wasm` sha256:
  `97959ed1f963c15786ef3c09a01b28cadc4ad991aa9828f94c6c027e4a1cfd4d`.
- Historical seed sha256:
  `3f58bee9e33aecf79991a2e2bdfa1f81926d625aec9825d56427dacb857f53b5`;
  source `96333190cc5e6105cf382406e0b3b79f63879c37` remains absent from
  `soil-rust` history. The pin is source-verified; seed reconstruction remains
  open.
- Next actual Stage 3 blocker: `macroexpand` (then `read`/`eval` and the rest of
  the meta-level).
- No fixed-point byte comparison is claimed.
