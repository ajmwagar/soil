# Soil provider for Loam's native live image

`tests/component-live-provider.soil` is the Soil side of Loam's native live
image. It proves a provider can keep its normal typed export while importing a
generic host safe-point seam.

```text
imports soil:records/records@0.1.0      (the existing Records host)
imports loam:image/handler@0.1.0        (host-owned override)
exports marbles:facade/facets@0.1.0     (unchanged consumer ABI)
```

The built-in path scans the host-bound Records collection. When the host has an
active override, the same export returns the override value. No compiled code is
rewritten and the consumer WIT does not change.

`tests/component-live-consumer.soil` imports the facade and exports a world-level
`probe: func() -> u32`, which the live image host invokes repeatedly in one
`Store`.

```sh
scripts/test-component-live.sh
```

The script builds both components, checks the WIT imports/exports, and composes
the provider into the consumer with `loam plugin compose`. Loam's
`live_image` test proves the persistent Store, same-PID patch, generation CAS and
authorized REPL; see `mycelium-linux/loam` `docs/live-image.md`.

This is a transient host handler, not durable activation. Restart replay and VFS
patch rollback are a later increment.
