# Journals library reference

These are the versioned, Tend-resolved libraries used by the stable Journals.
Every source is an ordinary Soil file; no notebook defines a parallel resolver
or copies a package body.

| Library | Version | Manifest | Purpose |
|---|---|---|---|
| `lib/signal.soil` | 1.0.0 | root member | typed signals, deterministic sampling, bounded FFT, analysis rows, WAV |
| `lib/mu.soil` | 2.0.0 | root member | canonical `soil.mu.plot.v1` and `soil.mu.reactive.v1` contracts |
| `lib/mu_api.soil` | 1.0.0 | root member | concise typed-signal/spectrum composition over Mu |
| `lib/math.soil` | 1.0.0 | root member | typed symbolic wrapper, engine-derived LaTeX safety |
| `lib/data.soil` | 1.0.0 | `packages/data/tend.soil` | descriptive statistics, summary rows, histograms |
| `lib/mycelium.soil` | 1.0.0 | `packages/mycelium/tend.soil` | reusable Mycelium fleet/resource/service client and Mu widgets |

The deployed manifest is `journals-runtime.tend.soil`; `tend lock` writes
`tend.lock.json` and a data-only `tend.context.soil`. Both the canonical Loam
REPL/image and the Journals kernels load the same verified context. A missing
or tampered source is a typed fail-closed error, never a notebook fallback.

```text
docs/libraries/signal.md
docs/libraries/mu.md
docs/libraries/math.md
docs/libraries/data.md
docs/libraries/mycelium.md
```
