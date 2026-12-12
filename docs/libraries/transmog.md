# transmog

`packages/transmog` (`journals-transmog@0.1.0`) is the single versioned Tend
package for Transmog engineering output. It is a **reader/composition layer
only**: Transmog owns CAD, tessellation, feature recovery, DFM, CAM types and
measurement. The package does not create a second geometry, mesh, DFM, CAM, FEA
or CFD engine.

```lisp
(transmog/report-summary report)
(transmog/finding-rows (field report :dfm))
(transmog/finding-rules (field report :dfm))
(transmog/families (field report :dfm))
(transmog/find-feature (field report :features) "feature-2")
(transmog/finding-feature report finding)
(transmog/feature-summary feature)
(transmog/variant-summary variant)
```

The report it consumes is the actual JSON emitted from Transmog's existing
kernel/DFM path, including `Recovered.steps[].surfaces` face/patch/role/kind
references. There is no Transmog-specific WIT/Spore/provider contract in the
inspected source; the existing generated capability bindings in this workspace
are Soil VFS/records/HTTP. The cached artifact is therefore loaded through those
existing seams and never through a newly invented provider.

Contract test:

```sh
wasmtime run --dir . "$SOIL_WASM" --prelude core/prelude.soil --call main \
  std/bindings/wasi-io.generated.soil std/bindings/wasi-cli.generated.soil \
  std/wasi/stdio.soil std/wasi/fs.soil \
  packages/transmog/lib/transmog.soil packages/transmog/tests/transmog.soil \
  tests/transmog-contract.soil
```

The package does not claim FEA, CFD, CAM toolpaths or a manufacturing release.
