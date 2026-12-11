# Libraries and Development

Live image, Tend/Present and Mu examples. These are development surfaces, not
production data access.

- [MuGallery](MuGallery.ipynb) — four substantial typed Mu plots, SVG first paint through the canonical Present renderer
- [MuPreview](MuPreview.ipynb) — the earlier preview transport; kept for comparison
- [LoamSession](LoamSession.ipynb) — existing Desktop image bind and documented REPL gap
- [Core](Core.ipynb), [Present](Present.ipynb), [Signal](Signal.ipynb) — reusable building blocks

Mu and Loam image ownership is coordinated with the Mu gallery worker and the
native Director lane. This index does not change their kernels or image state.

## High-level Signal/Mu API (Tend-resolved)

`lib/signal.soil` 1.0.0 provides typed signal/spectrum values, deterministic
sampling, bounded 64-point FFT, analysis rows and WAV bytes. `lib/mu_api.soil`
1.0.0 composes those typed values into the canonical Mu Present contract and
infers title, axes, units, series names, domain and default styling.

```soil
(let ((sine (signal/sine 500 6000 (list :name "sine")))
      (square (signal/square 1000 4000 (list :name "square"))))
  (mu/signal-lab
    "Signal Lab"
    (list sine square)
    (list (mu/control "f1" "signallab/f1" "sine frequency"
                      "range" 50 3500 10 (signallab/f1) "Hz"))
    "source"))
```

For a plain plot, `(mu/line signal-or-signals opts)`; for a spectrum,
`(mu/spectrum typed-spectrum opts)`. `opts` is an ordinary Soil keyword record
(`:title`, `:x-label`, `:y-label`, `:source`, `:legend`), and unknown keys are
ignored. The low-level `lib/mu.soil` `mu/*-spec` functions remain available for
advanced plots. SignalLab now has two executable cells (parameter definitions +
one composition call) instead of an inline DSP definition cell.
