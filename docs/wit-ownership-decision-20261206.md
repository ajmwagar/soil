# WIT ownership decision, 2026-12-06

Status: **decision record**, not a migration. No WIT was copied or renumbered.

Basis:

- Soil canonical head `1d20ab7e45b2f5fe736321fa163f78fb1cdb1697` (Tend #33 + discovery #67).
- Loam canonical head `14dc87c0b9a46ad9243928392d9975f02c5678ff` (#254/257/258).
- Actual host implementation, generated Soil bindings, and `wasm-tools component wit -j`.
- `scripts/wit-discovery.py` fails closed when one package/version has different bytes.

## Decision

| Package | Authoritative for execution | Authoritative text | Exact evidence | Migration |
|---|---|---|---|---|
| `soil:http` | **Loam `0.2.0`** | Loam `0.2.0` | Loam implements `response-stream` and `open`; Soil generated binding is `0.1.0` | Regenerate Soil `std/bindings/soil-http*` from 0.2.0, update `soil:http/fetch` consumers, then retire 0.1.0. Do not overwrite either tree before that review. |
| `soil:inference` | **Loam `0.3.0`** | Loam `0.3.0` | Loam has the host implementation; Soil `0.4.0` has no working host path and Tend refuses resource streaming | Treat Soil `0.4.0` as an unimplemented proposal. Either implement its ABI in the host with a new reviewed version or retire it. Do not advertise 0.4.0 as available. |
| `soil:streams` | **Both `0.1.0`** | **Soil text** | WIT ABI is identical; files differ only in comments/bytes | Sync the Loam copy to the Soil digest without a version bump, after an exact diff review. No ABI change. |

Digests at decision time:

```text
soil:http@0.1.0      Soil  75524bebf178ae7a57d9c25247b6449d4e49e18ed34c1ac935ad7d7240479489
soil:http@0.2.0      Loam  deebce0875195c08b0cbe2316b75adae9db6aa928692b2531f84f44aa4248d37
soil:inference@0.4.0 Soil  33fd4d3147ffa8379e77a6dab736c25fcb31145ac02d6c1a278ece15e767fed2
soil:inference@0.3.0 Loam  a80aec12420af690191e2dc0e266115776184c5d366b5667f8df77e52a2d916f
soil:streams@0.1.0   Soil  3d0083afa9fe7a7f93ba140741dc3c6c9217765b3089c7ec5cb12ad74b22c59d
soil:streams@0.1.0   Loam  e7baaca27c6162c6d44f38a9f760182a9cf2f3e66cd16782528b9f17c905675d
```

## Non-decisions

- VFS, VFS mutation, VFS CID, Index and Records remain Loam host contracts until a
  separate owner-reviewed package migration.
- Compiler resource `own`/`borrow`/`drop`/`export` lowering is not claimed. Loam's
  `#255` resource wrapper is a WAT composition fixture, not Soil compiler output.
- No fleet, sharing, sync, or agent policy is changed by this record.
