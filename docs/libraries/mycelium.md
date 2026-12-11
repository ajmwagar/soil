# Mycelium fleet client (`lib/mycelium.soil` 1.0.0)

`lib/mycelium.soil` is a pure Tend client library for already-authorized
Mycelium CLI snapshots. It does not shell out, fetch, grant access, or create a
second inventory. A notebook captures the existing CLI output with
`scripts/capture-mycelium-snapshot.sh`, reads the JSON, and calls one reusable
composition function.

## Identity

```soil
(mycelium/version)   ; "1.0.0"
(mycelium/provider)  ; "soil:mycelium@1.0.0"
```

## API

```soil
(mycelium/count-observations snapshot)  ; kind -> count record
(mycelium/rows snapshot)                ; ((kind count) ...)
(mycelium/total snapshot)
(mycelium/kind-count counts kind)
(mycelium/frontdoor-rows frontdoor)
(mycelium/kpi-rows resources services frontdoor)
(mycelium/overview-bundle resources services frontdoor source)
```

`overview-bundle` returns one `soil.mu.reactive.v1` value with:

- a typed summary table (`resources`, GPU/storage counts, services, service
  kinds, frontdoor routes/endpoints, TLS state);
- typed resource-kind and service-kind tables so the bar categories are named;
- a `mu/bars` resource-kind widget;
- a `mu/bars` service-kind widget.

The widget composition is reusable: `lib/mu_api.soil` now exports
`(mu/bars title ((label value) ...) opts)`.

## Source of truth

```sh
scripts/capture-mycelium-snapshot.sh data/mycelium
```

This writes `resources.json`, `services.json`, `frontdoor.json`, and a
`PROVENANCE.json` with the exact commands and capture time. The notebook reads
those files through the existing image `fs/read`; the Tend client owns the
shaping. No mock data is embedded in the notebook and no private records or
credentials are captured.

## Boundaries

- This is a read-only client over CLI JSON, not a new Mycelium API/registry.
- Snapshot age and source command are visible in `PROVENANCE.json`.
- A missing or malformed JSON file is an execution error; the client does not
  invent counts.
