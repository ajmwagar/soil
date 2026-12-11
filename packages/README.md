# Tend library packages

These are package manifests for reusable libraries. They use the existing Tend
manifest grammar and point at canonical source; no package body is copied.

```text
packages/mu/      Mu -> canonical lib/mu.soil + presentation package
packages/math/    high-level statistics/signal wrapper, doctests in tests/
```

`packages/mu` depends on `lib/tend.soil` (package `presentation`), which depends
on `tools/devex` (audio + low-level presentation). `lib/mu.soil` is owned by the
Journals worker; this lane only declares its package context.
