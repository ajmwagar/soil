# Native Soil MCP endpoints — Studio + Pris — 2026-12-14

Status: **two independent native endpoints are live; service-lease and
mcp.myc routing are not yet qualified on Pris. No production anycast cutover
is claimed.**

## Endpoints

```text
Studio:  http://100.108.9.93:18811/mcp  (Tailscale overlay address)
         launchd dev.fpl.soil-native-mcp
         binary ~/.local/bin/soil-dev-mcp
         bind 100.108.9.93:18811, --allow-remote-listen, 0600 local subject
Pris:    http://100.74.130.83:18871/mcp
         systemd --user soil-native-mcp.service
         binary ~/.local/bin/soil-dev-mcp, static musl
         sha256 19d7f5bc667a1741b635e7fe363a521fbbc578d65dfa60f64933e4007f92dfac
```

Both use the existing native Soil image MCP server, a local bearer subject,
bounded eval, durable dispatch intent/receipt journal, and no Agora proxy.

## Studio overlay diagnosis

The original Studio listener was bound `127.0.0.1:18811` while the lease
advertised `100.108.9.93:18811`. Pris correctly got `connection refused`: this
was a loopback-only listener, not a missing route. The Studio `iroh-tun` overlay
is `fd7a:115c:a1f0:0:bf7:2158:8dcd:2e5f/128` on `utun220`; binding and
connecting to that address from Studio itself timed out, so it is not the
working service transport on this host. The existing Tailscale address
`100.108.9.93` is routable from Pris (and from Studio to Pris `100.74.130.83`).
The Studio listener was moved to `100.108.9.93:18811` with the explicit
`--allow-remote-listen` boundary; the macOS application firewall is disabled.
No public listener was opened.

Live checks from Studio to Pris:

```text
Studio /healthz via 100.108.9.93      200
Pris -> Studio /healthz               200
Studio -> Pris /healthz               200
Pris /healthz                          200
Pris unauth /mcp                       401
Pris tools/list                        23 tools
Pris soil_dev_eval (main)              typed ["answer",42]
Pris soil_dispatch                     completed, executed true
same key replay                        replayed true, executed false
Pris service restart                   receipt completed, same_process false
same key replay after restart          replayed true, executed false
```

Authenticated cross-node canary (temporary subject, removed afterwards):

```text
Pris -> Studio tools/list              200, 23 tools
Pris -> Studio soil_dev_eval           typed ["answer",42]
Pris -> Studio soil_dispatch           completed, executed true
Pris -> Studio replay                  replayed true, executed false
Studio -> Pris tools/list              200, 23 tools
Studio -> Pris soil_dev_eval           typed ["answer",42]
```

Studio service restart was followed by Pris -> Studio health 200 and Studio ->
Pris health 200. Pris durable receipt survived its own service restart with
`same_process=false`.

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

The Studio lease persists and renews under
`dev.fpl.mcp-native-announce`. The Pris local `application-services.json`
removes the same observation within ~2 seconds; the announcer logs success and
retries, but another local catalogue writer drops the unsigned Soil lease. This
is a precise blocker for Pris anycast membership, not an endpoint failure. The
lease is `unsigned-dev`; the signed publisher grant/trust path is not
available here and was not bypassed.

## mcp.myc

`mcp.myc` remains the existing OAuth LKG route (`http://100.108.9.93:8805`).
A separate `mcp-native.myc` route was attempted and then reverted because the
frontdoor request returned `401 unauthorized` before the native endpoint saw
it; the existing frontdoor target-credential/auth policy is not qualified for
the native bearer. No change to `mcp.myc` was left in place. The frontdoor
healthy response is not evidence of native routing.

To cut `mcp.myc` over safely, the frontdoor/gateway owner must authorize a
route/target credential for the native endpoint and verify health-gated
selection. The current native endpoint uses a local bearer subject; the
frontdoor currently strips/replaces `authorization` per target.

## Root tunnel owner action

The root `iroh-tun` owner must repair own-overlay local service delivery (or
document the supported bind address for services) before a native listener can
advertise its `fd7a` address. The current workaround uses the existing
Tailscale overlay address and does not change the root LaunchDaemon.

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
