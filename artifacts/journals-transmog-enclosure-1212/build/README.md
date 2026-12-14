# Build provenance

One-off export harness for the cached Transmog enclosure report. It was built
against the copied Transmog workspace with the pinned `black_book` revision and
OCCT 7.9 on `pris` (Ubuntu 24.04 container):

```sh
cargo build --release -p transmog-engineering-export
bracket-export enclosure-coupon.ron <out> enclosure-coupon
```

The harness only calls existing Transmog owners; it is not installed as a
Journal, Spore or provider. The checked-in enclosure JSON is the actual output.
