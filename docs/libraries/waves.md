# Waves and scalar fields (`lib/waves.soil` 1.0.0)

`lib/waves.soil` is a host-free, versioned Soil library for the analytic wave
and scalar-field gap not covered by `black_book`. The audited Rust library has
no wave interference/standing-field API (`naca_airfoil` is geometry only), and
no installed Loam WIT/IPC provider exists. This library does not reimplement
`black_book` fluids, NACA geometry, kinematics or orbital algorithms. See
`docs/receipts/black-book-capability-audit-1212.md`. It produces ordinary typed `soil.field.scalar.v1` records that the
canonical Mu/Present renderer paints as a heatmap.

## Package identity

```soil
(waves/version)   ; "1.0.0"
(waves/provider)  ; "soil:waves@1.0.0"
```

The package manifest is `packages/waves/tend.soil`; it depends on the versioned
numerics package. The Journals runtime manifest records the same source and the
resolved context verifies its digest.

## API

```soil
(waves/wavenumber wavelength)                 ; 2π/λ
(waves/angular-frequency speed wavelength)    ; 2πc/λ
(waves/standing amplitude k omega x t)        ; A sin(kx) cos(ωt)
(waves/standing-points amplitude k omega x0 x1 count t)
(waves/interference sources wavelength speed t x y)
(waves/interference-field sources nx ny x0 x1 y0 y1 wavelength speed t)
(waves/standing-field amplitude kx ky omega nx ny x0 x1 y0 y1 t)
(waves/double-slit-points lambda d L x0 x1 count)
(waves/field nx ny x0 x1 y0 y1 unit f)        ; typed scalar field
```

A source is an association list with `:x`, `:y`, `:amplitude` and `:phase`.
Lengths are metres, time seconds, frequency hertz and phase radians. The
two-dimensional interference field sums

```text
A_i / sqrt(r_i) * sin(k r_i - omega t + phi_i)
```

with a small distance regularisation near a source. This is a **linear scalar
wave model**, not a nonlinear free-surface/CFD solver.

## Typed scalar field

```text
soil.field.scalar.v1
  nx, ny, x0, x1, y0, y1
  values        ; row-major flat list of length nx*ny
  z-min, z-max
  unit
```

`lib/mu_api.soil` turns the field into a portable `soil.mu.plot.v1` heatmap
spec. MuPresent paints discrete cells, a labelled colour scale and hover
readouts. The renderer does not invent data and has no continuous zoom for a
discrete field.

## Numeric contracts

`lib/tests/waves.soil` checks known standing-wave values, double-slit maxima and
minima, typed-field shape/extrema, and left/right symmetry of a symmetric
two-source field. Run after `lib/numerics.soil`:

```sh
wasmtime run --dir . "$SOIL_WASM" --prelude core/prelude.soil --call main \
  std/bindings/wasi-io.generated.soil std/bindings/wasi-cli.generated.soil \
  std/wasi/stdio.soil std/wasi/fs.soil \
  lib/numerics.soil lib/waves.soil lib/tests/waves.soil tests/waves-contract.soil
```

## Boundaries

- The double-slit curve is the normalized scalar far-field approximation
  `cos²(π d x / λ L)`; it omits polarization, finite slit width and near-field
  effects.
- The default WaveLab grid is deliberately bounded so the live image can
  recompute it interactively. It is not a high-resolution field solve.
- No GPU path is used or claimed.
