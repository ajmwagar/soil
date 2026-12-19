# Data and statistics (`lib/data.soil` 1.0.0)

`lib/data.soil` is a host-free, versioned Soil library for descriptive
statistics over ordinary Soil lists. It never fetches data, writes a table
store, or opens a records/VFS handle. Notebooks keep their own authorized data
source and use this library only for computation and typed rows.

## Package identity

```soil
(data/version)   ; "1.0.0"
(data/provider)  ; "soil:data@1.0.0"
```

The Tend package manifest is `packages/data/tend.soil`; its source is the
canonical root member `lib/data.soil`. The Journals runtime manifest records the
same file in the Journals runtime manifest (`ajmwagar/soil-jupyter`) and the
resolved context verifies its SHA-256 before load.

## API

```soil
(data/sum xs acc)          ; sum with an explicit initial accumulator
(data/count xs)            ; list length
(data/mean xs)
(data/variance xs)         ; population variance
(data/stddev xs)
(data/rms xs)
(data/min xs) (data/max xs) (data/range xs)
(data/median xs)           ; sorts a copy; even counts average the middle pair
(data/summary xs)          ; typed soil.data.summary.v1 record
(data/rows xs)             ; stable ("label" "value") rows for Present tables
(data/histogram xs bins)   ; typed soil.data.histogram.v1 equal-width histogram
```

`data/histogram` uses the observed min/max and makes the last bin inclusive so
the maximum is never dropped. The caller owns the bin bound; this library does
not allocate unbounded buckets.

Example:

```soil
(let ((xs (list 1 2 3 4)))
  (data/summary xs))
```

Result:

```soil
((:schema "soil.data.summary.v1")
 (:provider "soil:data@1.0.0")
 (:count 4) (:sum 10) (:mean 2.5)
 (:variance 1.25) (:stddev 1.118033988749895)
 (:rms 2.7386127875258306)
 (:min 1) (:max 4) (:range 3) (:median 2.5))
```

## Executable contract

`lib/tests/data.soil` covers the public values, typed summary, even/odd median,
dispersion, and histogram max preservation. Run under the qualified runtime:

```sh
wasmtime run --dir . "$SOIL_WASM" --prelude core/prelude.soil --call main \
  std/bindings/wasi-io.generated.soil std/bindings/wasi-cli.generated.soil \
  std/wasi/stdio.soil std/wasi/fs.soil \
  lib/data.soil lib/tests/data.soil tests/data-contract.soil
```

The test is deterministic and has no capability, clock, network, or records
dependency.

## Boundaries

- Descriptive statistics only; no hypothesis tests, regression, or time-series
  model is claimed.
- Population variance is used unless the caller implements a sample correction.
- The library returns ordinary typed Soil values; Present/Mu remain the only
  renderers and the notebook keeps the authorized data source.
