# Tend fast lock/load receipt — 2026-12-11

Task: `tend-native-source-digest-1211`.
Scope kept minimal: native SHA-256 seam + one verified Tend context loader.

## Revision

```text
Tend branch  feat/tend-native-source-digest-1211
code         b03ca2a
docs/receipt 7dc7ddf
runtime      4881bec  (feat/native-byte-digest-1211)
soil-wasm    f3ef98c50eacacfee7f0d4fbfd39ed012f1de438048bd15277c6c3c1d626db2c
```

No global binary install; no service restart.

## Actual full-library benchmark

Clean checkout from `git archive HEAD`, real `packages/math` dependency chain:
`math -> mu@0.3.0 -> presentation@0.3.0 -> presentation-lower`.
36,406 bytes, 5 sources, 3 dependency packages + math root.

```text
tend lock                 44 ms
tend lock --check         29 ms
tend context --check      27 ms
context load + compute    39 ms   -> (6 4 3.5355339059327378)
lock sha256               94de37f2a8b97cc22981cdb99f2f860677bf24627e794de6891cd7050cc522cd
deterministic relock      yes
```

Journals live workspace, read-only qualification:

```text
tend lock --check         30 ms
context load              29 ms   -> ("1.0.0" "1.0.0")
lock sha256               0b1a982ad32dc9cfe80c59ebb3d732645d6701bff6eaf79b5c6a4d3ab483bb8f
context sha256            13300fd36d4771dec84d555f9dcbe01cb4fc005545a9f21a6a5f0cab0842d52e
```

Earlier bounded native digests: 36,696-byte canonical set 103 ms;
1 MiB source 111 ms. Legacy pure-Soil context fallback: 14.1 s for a
300-byte lock + 20-byte source (compatibility path only).

## Integrity preserved

- `tend.lock.v1` SHA-256 identity, manifest digest, reproducible root and
  transitive source path/bytes/digest, pinned git url/rev.
- `tend.context.v1` is data-only and calls the canonical
  `tend/context-load` with lock path + expected lock digest.
- Loader rejects wrong lock digest, stale manifest, missing sources, digest
  mismatches, absolute paths, `..` traversal, missing `fs/read`, and missing
  digest capability with typed errors.
- No raw generated loads; only verified source strings are loaded.
- Every source and the manifest are tampered in the fixture; both
  `tend lock --check` and the runtime loader must reject.

## Tests

```text
TEND-PACKAGE-OK  8/8  lock e62d78ae9d53f9428e0cb6b584d6975e0a40c144c0183bfcfd025a3c1ef2e307
TEND-NATIVE-DIGEST-OK  canonical 103 ms / 1 MiB 111 ms
core tests        200 passed, 0 failed, 0 skipped
Actual Jupyter    MathLab 4/4 code cells, no errors (VFS proof below)
```

VFS evidence:

```text
artifacts/tend-native-source-digest-1211/jupyter/MathLab.executed.ipynb
  blake3:fc3192a27dc0c9f4ae86785c20e93b81501264b0296c0952d2336ceedb116749
artifacts/tend-native-source-digest-1211/jupyter/MathLab.proof.json
  blake3:fc257fe5ac50f16604a4c75270f97a9da96ea2fcf5cce504e95e4b50f9094539
```

## Journals delivery

Worker branch merged `b03ca2a`/`7dc7ddf` at `4d1771c` and has applied the required
loader modules plus the data-only context. Its final commit/ACK is still
pending. Qualified runtime/context:

```text
SOIL_WASM=/home/ajmwagar/work/soil-rust-native-digest-1211/target/wasm32-wasip2/release/soil-wasm.wasm
sha256 f3ef98c50eacacfee7f0d4fbfd39ed012f1de438048bd15277c6c3c1d626db2c
context lock sha256 0b1a982ad32dc9cfe80c59ebb3d732645d6701bff6eaf79b5c6a4d3ab483bb8f
```

## Remaining blockers

- Journals worker final commit/ACK pending; no merge/push authority on this
  branch, so the Marbles task stays `review`, not closed.
- Runtime wasm is qualified in an isolated worktree target, not installed
  globally (intentional).
- Legacy pure-Soil fallback remains slow above a few KiB; it is not the path
  for full library locks.
