# Waves and scalar fields (`lib/waves.soil` 1.1.0)

`lib/waves.soil` is a host-free, versioned Soil library for the analytic wave
and scalar-field gap not covered by `black_book`. The audited Rust library has
no wave interference/standing-field API (`naca_airfoil` is geometry only), and
no installed Loam WIT/IPC provider exists. This library does not reimplement
`black_book` fluids, NACA geometry, kinematics or orbital algorithms. See
`https://github.com/ajmwagar/soil-jupyter/blob/master/docs/receipts/black-book-capability-audit-1212.md`. It produces ordinary typed `soil.field.scalar.v1` records that the
canonical Mu/Present renderer paints as a heatmap.

## Package identity

```soil
(waves/version)   ; "1.1.0"
(waves/provider)  ; "soil:waves@1.1.0"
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
(waves/interference-live opts)                ; declarative live experiment record
(waves/interference-scene opts)               ; portable animation scene record
(waves/interference-parameters opts)          ; typed control declarations
(waves/interference-sum-with sources x y t k omega regularization)
```

`waves/interference-live` is the notebook-facing declarative API. It owns the
scientific defaults, typed controls (definitions, ranges, steps, units), compact
sources, model metadata, probe, animation clock and scene buffers. The notebook
declares only visible overrides such as `:wavelength`, `:separation` and
`:speed`; advanced callers can override `:grid`, `:domain`, `:fps`,
`:duration`, `:amplitude`, `:regularization`, `:display-min/-max`,
`:probe-time`, `:probe-grid` and `:probe-domain`. Omitted keys keep the library
defaults.

```soil
(waves/interference-live
  (list (list :wavelength 0.02)
        (list :separation 0.08)
        (list :speed 0.10)))
```

The returned record is `((:controls ...) (:scene ...) (:source ...))`; combine
it with `(mu/field title experiment)` to produce the reactive bundle. No
simulation clock, event routing, buffer management or renderer internals belong
in the notebook.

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
minima, typed-field shape/extrema, left/right symmetry of a symmetric
two-source field, declarative defaults/overrides, and exact equivalence of the
regularization-aware helper with the legacy default clamp. Run after `lib/numerics.soil`:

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
- The default live scene is the fixed analytic WGSL path; no notebook-specific
  shader, event router or buffer code is added.
- `waves/angular-frequency` retains its historical signature; the declarative
  scene computes `omega = k * speed` explicitly because that is the model used by
  the fixed shader and probe.
