# Self-host value representation — 2026-12-06

Status: first semantic representation increment; Stage 3 is **not complete**.

## Change

The prior object check was a single bit-62 heuristic. A large integer with that
bit set could be accepted as a heap handle and then read as a cons or text
header. The runtime now uses a disjoint handle band:

- ordinary integers are immediate outside `[2^40, 2^40 + 2^32)`;
- object handles are `handle-base() + low-32-bit pointer`;
- object headers carry an exact magic+kind word; `rt/tag?` requires an aligned,
  in-heap pointer and an exact header match;
- `rt/int` boxes any numeric value whose bit pattern falls in the band as
  kind=4, so it cannot be mistaken for another object kind.

The handle base/span/magic are computed from small operands because the
self-hosted compiler's `wasm/sleb` uses a subtract-loop divisor and cannot encode
large literals efficiently.

## Verification

```sh
scripts/test-selfhost-objects.sh
# 46/46 probes, selfhost-objects: ok
```

New differential probes:

- `rt/test-band-number-not-list`
- `rt/test-band-number-not-text`
- `rt/test-band-address-normalized-not-list`
- `rt/test-band-number-box-roundtrip`
- `rt/test-negative-not-object`
- `rt/test-object-header-kind`

They cover the band boundary, negative integers, exact object-kind headers,
boxed-number round trips, and 3-byte/4-byte UTF-8 emission.

UTF-8 probes added in the same increment:

- `rt/test-string->bytes-utf8-3` (U+20AC)
- `rt/test-string->bytes-utf8-4-first` / `rt/test-string->bytes-utf8-4-last` (U+1F600)

```sh
SOIL_WASM=$HOME/.local/share/soil/current/bin/soil-wasm.wasm \
  scripts/run-core-tests.sh
# 203 passed, 0 failed, 0 skipped
```

Exact Stage 3 receipt at this commit:

```json
{
  "schema": "soil.selfhost.stage3.receipt.v1",
  "status": "blocked",
  "blocker": "macroexpand",
  "exit_code": 1,
  "soil_wasm_sha256": "97959ed1f963c15786ef3c09a01b28cadc4ad991aa9828f94c6c027e4a1cfd4d",
  "runtime_sha256": "8a82721e35cfac96e7c8ae5bc6ff89d095a9c126353a26be7e783e503174b437",
  "core_sha256": "bb3cdce49ac1308f599d303afafcf642b92f654bca729622f0986f4b2e79d1da",
  "output_sha256": "35b27e422cf334f5b4ac3a0e21a69a250d829eb8f7dad885a55fdce1957505c3"
}
```

No Stage 3, Stage 4, fixed-point, or full-domain codegen-normalization claim is
made here. The next step is to lower numeric constants/results in the self-host
target through `rt/int`/runtime numeric helpers and then continue Unicode/UTF-8
and the remaining primitive contracts.
