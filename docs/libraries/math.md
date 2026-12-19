# Symbolic math (`lib/math.soil` 1.0.0)

`lib/math.soil` is the stable typed wrapper over the installed
`fpl:symbolic/math@0.1.0` provider (package: `ajmwagar/spores`,
`spores/symengine-math`). The provider owns the SymEngine engine; this
library owns typed values, provenance, plot requests, and the LaTeX transport
check. Notebooks never author raw provider JSON.

## Identity

```soil
(math/version)     ; "1.0.0"
(math/provider)    ; "fpl:symbolic/math@0.1.0"
(math/capabilities)
```

## API

```soil
(math/expr expression variable)
(math/result operation precision expression latex numeric)
(math/plot-request expression variable start end count)
(math/latex-safe? latex)
```

A result is `soil.math.result.v1` and carries the engine-derived LaTeX plus a
`text/plain` fallback. `math/latex-safe?` rejects raw HTML and active TeX
commands (`\href`, `\url`, `\html`, `\input`, `\begin`, `\end`, …); it does not
invent LaTeX. The symbolic kernel applies its own length/forbidden-command check
before emitting `text/latex`, so MathJax renders only engine output.

## Native LaTeX path

```text
SymEngine provider -> typed result -> lib/math.soil safety check
  -> symbolic_kernel text/latex + text/plain fallback -> Jupyter MathJax
```

The notebook uses the high-level forms (`math/expr`, `math/differentiate`,
`math/simplify`, `math/evaluate`, `math/sample`, `math/plot`, `math/explore`) and
a reactive Mu f/f′ plot. Exact/approximate operations run behind the provider's
hard preemptive timeout; a stalled worker is killed without restarting the
Journal kernel.

## Boundary

SymEngine is not a full CAS and this is not Mathematica equivalence. LaTeX is
engine-derived presentation, not a general TeX execution surface.
