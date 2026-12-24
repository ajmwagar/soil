# Numerical methods (`lib/numerics.soil` 1.0.0)

`lib/numerics.soil` is a host-free, versioned Soil library for the bounded
numerical-dynamics gap not covered by `black_book`. The audited `black_book`
source (revision `f5a7c0b`) provides the shared Rust linear algebra, transforms,
kinematics, orbitals, structural and fluid screens, but no generic RK4/Lorenz
API and no installed Loam WIT/IPC provider. This library therefore owns only
RK4, Lorenz-63, phase projections, measured initial-condition separation,
convergence helpers and the scalar primitives they need. It does not fetch
data, start an image, call Python, or reimplement `black_book` robotics,
orbital, NACA or structural algorithms. See
`https://github.com/ajmwagar/soil-jupyter/blob/master/docs/receipts/black-book-capability-audit-1212.md`.

`numerics/lorenz-trails` returns the two full 3D trails plus a bounded probe
used by the typed `soil.trajectory3d.scene.v1` presenter. The helper does not
draw, transcode or infer parameters.

## Package identity

```soil
(numerics/version)   ; "1.0.0"
(numerics/provider)  ; "soil:numerics@1.0.0"
```

The package manifest is `packages/numerics/tend.soil`; the Journals runtime
manifest records the same source and the resolved `tend.lock.v2` context
verifies its SHA-256 before load.

## API

```soil
(numerics/rk4-step f y t dt)              ; one classical RK4 step
(numerics/rk4 f y0 t0 dt steps)           ; ((time state) ...)
(numerics/lorenz-deriv state sigma rho beta)
(numerics/lorenz-run initial sigma rho beta dt steps)
(numerics/phase-points trajectory ix iy) ; ((x_i y_i) ...)
(numerics/sensitivity-points a b)        ; ((time log10 separation) ...)
(numerics/oscillator-run initial dt steps)
(numerics/oscillator-error dt steps)     ; known-solution error at t=dt*steps
(numerics/lorenz-experiment initial perturbation sigma rho beta dt steps)
(numerics/lorenz-live opts)                ; declarative scene record for Mu
```

`numerics/lorenz-live` exposes typed `sigma`, `rho`, `beta` and initial
perturbation (`epsilon`) controls. The generic `mu/trajectory3d` presenter owns
line/point GPU buffers, orbit/zoom/play/scrub, optional visible trail length,
and time/separation plots; the library still owns only the numerical flow.

`f` receives `(state time)` and returns a state-sized derivative list. States
are ordinary Soil lists; no array or native extension type is required. All
loops are bounded by the caller's step count.

`numerics/lorenz-experiment` returns a typed
`soil.numerics.lorenz.experiment.v1` record with reference and perturbed
trajectories, `x`–`z` and `y`–`z` phase series, a `log10` separation series and
summary rows. ChaosLab is a short composition over this record.

## Numeric contracts

`lib/tests/numerics.soil` checks:

- reduced-range sine/cosine against exact values;
- a harmonic oscillator against the known solution `(cos t, -sin t)`;
- RK4 convergence against the expected fourth-order error ratio;
- a Lorenz reference state at `t=1` for the standard parameters;
- deterministic repeated integration and growing initial-condition separation.

Run under the qualified runtime:

```sh
wasmtime run --dir . "$SOIL_WASM" --prelude core/prelude.soil --call main \
  std/bindings/wasi-io.generated.soil std/bindings/wasi-cli.generated.soil \
  std/wasi/stdio.soil std/wasi/fs.soil \
  lib/numerics.soil lib/tests/numerics.soil tests/numerics-contract.soil
```

## Boundaries

- Fixed-step classical RK4 only; no adaptive controller or dense output.
- The Lorenz model is deterministic and chaotic, not a weather forecast.
- `sensitivity-points` measures a trajectory separation; it does not estimate a
  Lyapunov exponent.
- Field sampling uses bounded fast sine/sqrt variants so the live image's
  evaluation step budget is respected. Full-precision functions are used by
  the scalar scientific tests.
