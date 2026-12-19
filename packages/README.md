# Tend library packages

These are package manifests for reusable libraries. They use the existing Tend
manifest grammar and point at canonical source; no package body is copied.

```text
packages/mu/      Mu -> canonical lib/mu.soil + presentation package
packages/math/    high-level statistics/signal wrapper, doctests in tests/
packages/data/    descriptive statistics -> canonical lib/data.soil
packages/mycelium/ Mycelium CLI snapshot client -> canonical lib/mycelium.soil
```

`packages/mu` depends on `lib/tend.soil` (package `presentation`), which depends
on `tools/devex` (audio + low-level presentation). `lib/mu.soil` is owned by the
Journals worker; this lane only declares its package context.

`packages/data/tend.soil` points at the canonical `lib/data.soil`; the
The Journals `journals-runtime.tend.soil` manifest in `ajmwagar/soil-jupyter`
also lists it as a root member so the live kernel and REPL load the same
verified bytes. API reference:
`docs/libraries/data.md`.
