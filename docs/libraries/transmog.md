# transmog

`packages/transmog` (`journals-transmog@0.2.0`) is the single versioned Tend
package for Transmog engineering output. It is a **reader/composition layer
plus typed provider request/evidence forms**: Transmog owns CAD, tessellation,
feature recovery, DFM and measurement; `black_book` owns the robotics math used
by the bounded native bridge. The package does not create a second geometry,
mesh, DFM, CAM, FEA, CFD or robotics engine.

## Cached-output helpers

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
references.

## Native provider

The live path is the separately installed Loam plugin
`fpl.engineering.native`, exporting `fpl:engineering/native@0.1.0` (provider
package: `ajmwagar/spores`, `spores/engineering-native`). It is a
function-only Wasm adapter over a native sidecar using the canonical
`loam:plugin/ipc@0.1.0` boundary. The sidecar links:

- `transmog-kernel` / `transmog-dfm` for a single-part DesignDocument, exact
  B-rep properties, DFM findings and a ray wall-thickness field;
- `transmog-dfm::mating` plus `transmog-draft` ISO 2768-1 tables for a
  dimensional stack-up;
- `black_book` at the audited revision `f5a7c0b` for planar two-link forward
  and damped-least-squares inverse kinematics.

```lisp
(transmog/native-provider)                  ; "fpl:engineering/native@0.1.0"
(transmog/native-owners)                    ; actual crate/revision provenance
(transmog/geometry-request design-ron label)
(transmog/stackup-request outer inner pitch class)
(transmog/fk-request link1 link2 q1 q2)
(transmog/ik-request link1 link2 target initial-q1 initial-q2)
(transmog/provider-evidence result)
```

The package owns only the typed request/evidence shape. It does not implement
CAD, tolerance or robotics algorithms, and no provider method is invented:
`geometry`, `stackup`, `forward-kinematics` and `inverse-kinematics` map to
actual owner functions.

Contract test:

```sh
wasmtime run --dir . "$SOIL_WASM" --prelude core/prelude.soil --call main \
  std/bindings/wasi-io.generated.soil std/bindings/wasi-cli.generated.soil \
  std/wasi/stdio.soil std/wasi/fs.soil \
  packages/transmog/lib/transmog.soil packages/transmog/tests/transmog.soil \
  tests/transmog-contract.soil
```

The package does not claim FEA, CFD, CAM toolpaths or a manufacturing release.
The exposed engineering domain is civil only: no weapon, targeting,
terminal-effects or weapon-manufacturing workflow.
