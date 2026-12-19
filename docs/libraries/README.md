# Journals library reference

These are the versioned, Tend-resolved Soil libraries used by Journals and other consumers.
Every source is an ordinary Soil file; no notebook defines a parallel resolver
or copies a package body.

| Library | Version | Manifest | Purpose |
|---|---|---|---|
| `lib/signal.soil` | 1.0.0 | root member | typed signals, deterministic sampling, bounded FFT, analysis rows, WAV |
| `lib/mu.soil` | 2.1.0 | root member | canonical `soil.mu.plot.v1`, reactive and scalar-field contracts |
| `lib/mu_api.soil` | 1.2.0 | root member | concise typed-signal/spectrum/XY/heatmap/field composition over Mu |
| `lib/math.soil` | 1.0.0 | root member | typed symbolic wrapper, engine-derived LaTeX safety |
| `lib/data.soil` | 1.0.0 | `packages/data/tend.soil` | descriptive statistics, summary rows, histograms |
| `lib/numerics.soil` | 1.0.0 | `packages/numerics/tend.soil` | RK4, Lorenz, phase portraits, convergence and initial-condition sensitivity; not a black_book replacement |
| `lib/waves.soil` | 1.1.0 | `packages/waves/tend.soil` | analytic interference/standing waves, typed scalar fields and declarative live experiments |
| `lib/mycelium.soil` | 1.0.0 | `packages/mycelium/tend.soil` | reusable Mycelium fleet/resource/service client and Mu widgets |
| `packages/transmog` | 0.1.0 | `packages/transmog/tend.soil` | one coherent Transmog report reader/composition package; no CAD/DFM/solver implementation |

The Journals runtime manifest, `journals-runtime.tend.soil`, and its
`tend.lock.json` / `tend.context.soil` now live in
[`ajmwagar/soil-jupyter`](https://github.com/ajmwagar/soil-jupyter). Both the
canonical Loam REPL/image and the Journals kernels load the same verified
context. A missing or tampered source is a typed fail-closed error, never a
notebook fallback.

```text
docs/libraries/signal.md
docs/libraries/mu.md
docs/libraries/math.md
docs/libraries/data.md
docs/libraries/numerics.md
docs/libraries/waves.md
docs/libraries/mycelium.md
docs/libraries/transmog.md

`black_book` is audited separately in
[`black-book-capability-audit-1212.md`](https://github.com/ajmwagar/soil-jupyter/blob/master/docs/receipts/black-book-capability-audit-1212.md).
It is not currently an installed Tend provider.
```
