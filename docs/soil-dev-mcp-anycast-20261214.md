# Native Soil MCP endpoints — Studio + Pris — 2026-12-14

Status: **two independent native endpoints are live; service-lease and
mcp.myc routing are not yet qualified on Pris. No production anycast cutover
is claimed.**

## Endpoints

```text
Studio:  http://100.108.9.93:18811/mcp
         launchd dev.fpl.soil-native-mcp
         binary ~/.local/bin/soil-dev-mcp
Pris:    http://100.74.130.83:18871/mcp
         systemd --user soil-native-mcp.service
         binary ~/.local/bin/soil-dev-mcp, static musl
         sha256 19d7f5bc667a1741b635e7fe363a521fbbc578d65dfa60f64933e4007f92dfac
```

Both use the existing native Soil image MCP server, a local bearer subject,
bounded eval, durable dispatch intent/receipt journal, and no Agora proxy.

Live checks from Studio to Pris:

```text
Pris /healthz                          200
Pris unauth /mcp                       401
Pris tools/list                        23 tools
Pris soil_dev_eval (main)              typed ["answer",42]
Pris soil_dispatch                     completed, executed true
same key replay                        replayed true, executed false
Pris service restart                   receipt completed, same_process false
same key replay after restart          replayed true, executed false
```

The Studio endpoint already had the same dispatch/restart receipt from the
earlier qualification.

## Service leases

Studio publishes a live Mycelium observation through the existing
`soil-spore announce` path:

```text
service/79aeea5b0828cab6/application/mcp-native
endpoint http://100.108.9.93:18811
kind mcp-native, ttl 240s, signed=false, principal=unsigned-dev
```

Pris also announces successfully:

```text
announced pris.fpl.myc as service/fa259d68a0b40a65/application/mcp-native
```

but the Pris local `application-services.json` removes that observation within
~2 seconds. The announcer keeps retrying; another local catalogue writer is
dropping the unsigned Soil lease. This is a precise blocker for Pris anycast
membership, not an endpoint failure.

## mcp.myc

`mcp.myc` remains the existing OAuth LKG route (`http://100.108.9.93:8805`).
A separate `mcp-native.myc` route was attempted and then reverted because the
frontdoor request was rejected before forwarding; the existing frontdoor
target-credential/auth policy is not qualified for the native bearer. No change
to `mcp.myc` was left in place.

To cut `mcp.myc` over safely, the frontdoor/gateway owner must authorize a
route/target credential for the native endpoint and verify health-gated
selection. The current native endpoint uses a local bearer subject; the
frontdoor currently strips/replaces `authorization` per target.

## Gaps

- **Cross-endpoint dispatch dedupe is not shared.** Each endpoint has its own
  receipt journal, so the same idempotency key on Studio and Pris is not a
  global replay. A shared dispatch authority (Records/Unibus) is required for
  cross-endpoint identity; local replay/restart is proven.
- **Canonical Desktop lineage is not attached.** The deployed image has no
  Desktop/Project Records/VFS grant; it is a pure image. Attaching canonical
  Desktop scope needs an explicit read-only grant/config and an owner-approved
  lineage association.
- **Pris lease persistence** is blocked by the local catalogue writer described
  above.
- **mcp.myc routing** is not cut over; the existing OAuth route is preserved.

No production `mcp.myc`/public OAuth route was changed by this native endpoint
work. The OAuth production state-authority work is separate and already live.
