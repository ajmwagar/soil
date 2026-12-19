# Mu presentation API (`lib/mu.soil` 2.1.0, `lib/mu_api.soil` 1.2.0)

`lib/mu.soil` owns the canonical typed specs consumed by the Mu Present Jupyter
renderer. `lib/mu_api.soil` is the concise facade over typed signals and
spectra; callers should prefer it for ordinary Journals.

## Identity and contracts

```soil
(mu/version)       ; "2.1.0"
(mu/provider)      ; "soil:mu/present@2.1.0"
(mu/api-version)   ; "1.2.0"
(mu/api-provider)  ; "soil:mu/api@1.2.0"
```

```text
soil.mu.plot.v1       ; schema, kind, title, source, axes, legend, series, optional table
soil.mu.reactive.v1   ; schema, title, parameters, outputs, source
```

## High-level facade

```soil
(mu/line signal-or-list opts)
(mu/spectrum typed-spectrum opts)
(mu/histogram typed-histogram opts)
(mu/xy-lines title series opts)
(mu/heatmap typed-field opts)
(mu/field title experiment)
(mu/animation-output id scene)
(mu/signal-lab title signals controls source)
(mu/control id definition label kind min max step value unit)
(mu/plot-output id spec)
(mu/table-output id columns rows)
(mu/audio-output id data rate channels bits)
(mu/reactive title parameters outputs source)
```

`(mu/field title experiment)` is the generic animated-field presenter. The
experiment record is produced by `waves/interference-live` (or another typed
experiment library) and carries `:controls`, `:scene` and `:source`; Mu emits
the `soil.mu.reactive.v1` bundle and one `animation` output. Notebooks do not
build controls, route events or write renderer/buffer code.

`opts` accepts `:title`, `:x-label`, `:y-label`, `:source`, `:legend`. The
facade infers series names, title, units, domain, and default colors from the
typed values. `(mu/histogram typed-histogram opts)` accepts the
`soil.data.histogram.v1` record from `lib/data.soil` and emits a bar plot with
inclusive-bin labels. `(mu/xy-lines title series opts)` takes already-computed
point series, and `(mu/heatmap typed-field opts)` accepts the
`soil.field.scalar.v1` record from `lib/waves.soil` and emits a heatmap. A
reactive cell returns a pure `soil.mu.reactive.v1` bundle; the kernel updates
only declared definitions and never replays a mutating cell.

The low-level `mu/*-spec` helpers remain public for advanced plots. The
Jupyter/notebook renderer is `MuPresent 0.6.0` (SVG-first Present Comm) with
scalar-field heatmap support. For browser/Tend sites, `lib/mu_html.soil` is the
host-free HTML/SVG renderer over the same `soil.mu.plot.v1` contract
(`mu/render-html`), with no scripting or duplicate data model.

## Hover contract

Line/spectrum/bar hover uses continuous nearest-visible-x selection over the
plot interior, midpoint Voronoi boundaries, a shared multi-series anchor,
stable first-source duplicate-x selection, preserved missing-y gaps, and
scatter-only screen-distance hysteresis. The Chromium pixel sweep in
`ajmwagar/soil-jupyter` (`integrations/jupyter/tests/test_mu_zoom_browser.py`) proves the snapped
crosshair is actually painted at every sampled interior x after real widget CSS
is injected.
