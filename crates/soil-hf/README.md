# soil-hf

Bounded Hugging Face capability for Loam/Soil. This is the smallest native
slice, not a Hub replacement and not a publisher.

## What it does

- Reads **public** model/dataset metadata through the canonical `hf-hub` Rust
  client (`ApiBuilder::with_token(None)`), pinned to the immutable commit SHA.
- Captures the file manifest, LFS `sha256`, Git blob id and (when the tree API
  provides it) Xet hash.
- Fails closed on private repositories, gated repositories, missing/unknown
  licenses not explicitly allowed, byte/file quotas, and files with no
  verifiable content identity.
- Produces a dry-run, content-addressed VFS import plan with dedupe, chunked
  resume metadata, and an explicit verification marker.
- Produces a bounded Parquet dataset plan targeting the existing `soil:index`
  book/query layer. Row streaming is deliberately marked blocked until that
  host owns an Arrow/Parquet reader.
- Resolves a UMIE profile only when repo id, immutable revision, config SHA-256
  and tensor-index SHA-256 all match the pinned UMIE catalog.
- Exports generated model/dataset cards and a dry-run release manifest. It does
  not publish, upload, accept terms, download weights, or include private data.

## No new registry / no secret path

The crate has no catalog service, database, scheduler, listener, or credential
store. It emits file plans for existing `soil:vfs`/`soil:index` owners. Private
HF access is intentionally blocked in this slice: it will only be enabled through
an existing authorized scoped Geode credential, never an ambient `HF_TOKEN` or
copied key.

## WIT

`wit/soil-hf.wit` defines the metadata/manifest/plan contract. Host/linker wiring
into the Loam runtime is an owner-reviewed follow-up; the Rust library and tests
are the executable slice.

## Tests

```sh
cargo test -p soil-hf
```

The default tests use only the tiny public metadata fixtures in
`tests/fixtures/`. To run the bounded live public metadata + UMIE hash canary:

```sh
SOIL_HF_LIVE=1 cargo test -p soil-hf live_public_metadata_and_umie_hashes -- --nocapture
```

That canary downloads only the small public `config.json` and
`model.safetensors.index.json` metadata files, never weights.

## Model-project fixtures

`project_tts.json` and `project_cad.json` reference the existing Verk model-project
fixtures by path/hash, without copying private weights or customer CAD data:

- `model/tts-jarvis`: `private-local`, no voice/reference rights granted.
- `model/verk-cad-dfm-transmog`: `blocked`, no customer CAD/drawing data included.

The dry-run release manifest always has `live=false`, `dry_run=true`,
`publication="not-published"` and `founder_approval_required=true`.

## Known blockers

- No authorized scoped Geode HF credential is wired, so private/gated access is
  blocked.
- No Xet verifier is available; Xet hashes are recorded but not claimed verified.
- No Arrow/Parquet reader is wired into the existing `soil:index` host; the
  dataset plan lists bounded Parquet files and the index target only.
- UMIE quantization/adapter lineage still lacks the HF revision/license/tool
  manifest fields; only exact public base artifacts resolve.
- No Loam host/linker registration or Loam owner review has been performed.
