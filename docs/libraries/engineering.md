# engineering

`lib/engineering.soil` is the versioned, host-free wrapper for cached Transmog
engineering artifacts. It is a reader/validator, not a CAD or solver engine.

```lisp
(engineering/cache-summary cache)
(engineering/cache-variant cache "d6")
(engineering/variant-summary variant)
(engineering/volume-check measured expected tolerance-mm3)
(engineering/bracket-volume base-x base-y base-z upright-x upright-y upright-z
                            hole-diameter base-holes upright-holes)
```

The current artifacts are produced by Transmog's existing geometry kernel,
`transmog-dfm` and `transmog-dfm::wall`. The wrapper records exact B-rep volume,
material mass, DFM verdict and the measured wall field, and can independently
check the measured volume against the closed-form two-prism-minus-holes formula.

Contract test:

```sh
wasmtime run --dir . "$SOIL_WASM" --prelude core/prelude.soil --call main \
  std/bindings/wasi-io.generated.soil std/bindings/wasi-cli.generated.soil \
  std/wasi/stdio.soil std/wasi/fs.soil \
  lib/numerics.soil lib/engineering.soil lib/tests/engineering.soil \
  tests/engineering-contract.soil
```

The wrapper does not claim FEA, CFD, CAM toolpaths or a manufacturing release.
