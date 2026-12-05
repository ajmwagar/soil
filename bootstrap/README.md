# Bootstrap pin

Canonical `ajmwagar/soil` contains no Rust implementation. The Rust bootstrap
lives in `ajmwagar/soil-rust`; Loam owns runtime hosts and effects.

`soil-rust.commit` pins the reviewed bootstrap source used by CI. The workflows
check out that exact commit; they do not follow `soil-rust` master silently.

## Seed provenance

`soil-rust/bootstrap/seed.txt` records the historical seed:

```text
sha256 3f58bee9e33aecf79991a2e2bdfa1f81926d625aec9825d56427dacb857f53b5
source 96333190cc5e6105cf382406e0b3b79f63879c37
```

The seed source commit is not present in the current `soil-rust` history, and
the installed `soil-wasm.wasm` hash is not the seed hash. This file does not
claim that lineage. It records the verified current pin separately; seed
reconstruction remains an open provenance task.
