# Signal and spectrum (`lib/signal.soil` 1.0.0)

`lib/signal.soil` owns typed signal/spectrum values and deterministic DSP. It
composes the canonical audio primitives in `tools/devex/audio.soil`; it does not
call Python, the browser, or a host capability.

## Identity

```soil
(signal/version)   ; "1.0.0"
(signal/provider)  ; "soil:signal@1.0.0"
```

## Types

```soil
soil.signal.v1         ; :name :rate :milliseconds :unit :frequency :amplitude :samples
soil.spectrum.v1       ; :name :source-name :rate :bins :bin-width :magnitudes :peak :dominant-bin :dominant-hz :unit
soil.signal.error.v1   ; typed library error
```

## API

```soil
(signal/sine frequency amplitude opts)
(signal/square frequency amplitude opts)
(signal/mix signals opts)
(signal/spectrum signal opts)       ; exactly 64 samples for the bounded FFT
(signal/analysis-rows signal)
(signal/analysis-rows-from signal spectrum)
(signal/component-rows signals nil)
(signal/wav-base64 signal)
```

`opts` is an ordinary keyword record: `:rate` (default 8000), `:ms` (default 8),
`:name`, `:unit`, `:frequency`, `:amplitude`. `signal/spectrum` returns
`soil.signal.error.v1` rather than silently padding or truncating when the
sample count is not the bounded 64-point size.

The high-level Mu composition is documented in
[`mu.md`](mu.md): `(mu/signal-lab ...)` consumes these typed values directly.

## Boundary

The 64-point FFT and normalization are deliberate bounded primitives, not a
general FFT library. Large arrays, window functions, and streaming DSP belong in
a later versioned package rather than notebook-local copies.
