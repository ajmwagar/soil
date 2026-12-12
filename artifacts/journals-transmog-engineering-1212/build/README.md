# Build provenance

This is the one-off export harness used for the engineering first cut. It was
compiled inside the copied Transmog workspace on `pris` (Ubuntu 24.04 container,
OCCT 7.9 copied from Agora-One) with:

```sh
cargo build --release -p transmog-engineering-export
bracket-export bracket-6.ron <out>/6 bracket-dia-6
bracket-export bracket-8.ron <out>/8 bracket-dia-8
```

The harness depends on the existing `transmog-core`, `transmog-kernel`,
`transmog-ingest`, `transmog-dfm`, `transmog-pipeline` and pinned `black_book`
crates. It is not installed as a Journal or a product surface. The checked-in
`bracket-*.ron`, geometry, DFM and scene JSON are the actual output files from
that run.
