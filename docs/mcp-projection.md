# Managed MCP capability projection

Epic: `mcp-dbec2f0074b7f2ff`  
Canonical MCP projection: `tools/mcp-projection.mjs`  
Schema: `fpl.loki.mcp-projection.v1`

## Contract

The projection consumes the existing MCP server catalog and the existing
Desktop context/grant. It does not create a second MCP registry, credential
store, or blanket grant.

```text
existing MCP server (HTTP)
  -> tools/list
  -> tools/call mcp.tool_list
  -> fpl.loki.mcp-projection.v1
  -> per-Desktop harness config
  -> tools/call mcp.tool_call (scoped live image)
```

The canonically observed live-image surface is:

```text
mcp.tool_list       authorized capability catalog
mcp.tool_call       one exact discovered capability
mcp.vfs             live image WIT tool (demo:vfs-shot/shot@0.1.0.take)
mcp.image.*         scoped live-image lifecycle
```

`mcp.tool_list` is catalog discovery only. `mcp.tool_call` is the call path. A
live-image call must pass through the existing Loam/live-image authorization;
the projection never mints an image grant.

## Shared Desktop grant

The canary used the existing context:

```text
/home/ajmwagar/work/mcp-http-candidate-1211/contexts/mcp-vfs.toml
id = "mcp-vfs"
principal_actor = "avery@fpl.dev"
desktop = "fpl"
```

`new_grant_created=false` and `blanket_grant=false` are asserted in the
projection and canary. A Desktop mismatch fails closed.

## Harness projection

- Pi and OpenCode receive an HTTP MCP server config with an environment
  reference only when the existing server requires a token.
- Codex, Claude Code, and Theseus are catalog-only in this lane; no subscription
  or harness entitlement is widened.
- Projection writes only to the disposable Desktop root and VFS. No global
  harness config is written.

## Canary

`scripts/mcp-canary.sh` uses the actual existing MCP services:

- `http://127.0.0.1:18768/` — `mcp-vfs` context, existing Desktop `fpl`
- `http://127.0.0.1:18771/` — denied image context

It records:

- actual `tools/list` and `mcp.tool_list`
- actual `mcp.tool_call` → live image `mcp.vfs` PNG content block
  (67 bytes, sha256 `57a7996b...`)
- denied image context and cross-Desktop mismatch
- projection to Pi/OpenCode config and catalog-only Codex/Claude/Theseus
- no secret, duplicate registry, global config, or blanket grant

## Codex WIT projection review

Codex landed `ee37517` in `/home/ajmwagar/work/fpl-codex-spore-1209`:
`fpl.codex.mcp-projection.v1` consumes `loamd image exports` and the existing
`loam-mcp --image-socket ... --image ... --policy ... --actor ... --desktop ...`
path. It admits only explicitly granted, read-only live-image tools and writes a
per-Desktop `CODEX_CONFIG` fragment. Actual canary on image `b`
(`avery@fpl.dev` / Desktop `fpl`) exposed
`demo_vfs_shot_shot_0_1_0_take`; `tools/call` returned a 67-byte PNG with
sha256 `57a7996b...`; Codex `mcp list --json` recognized
`fpl-codex-live-image`. Tests: 5/5 MCP, 11/11 full Codex.

**Ownership decision.** The canonical generic MCP projection deliberately keeps
Codex at `catalog-only`. Codex has a separate qualified WIT-derived per-Desktop
`CODEX_CONFIG` projection (`fpl.codex.mcp-projection.v1`, commit `ee37517`) with
an explicit Desktop grant and read-only `enabled_tools`. The canonical generic
projection must not duplicate that projection authority; its Codex reason names
the external projection and records `external_projection.commit=ee37517`. The
Codex implementation is accepted and merged on `pi/codex-spore-1209`; the
canonical generic path remains catalog-only by design.

Review blockers: real agent-initiated Codex MCP calls need an authorized
Responses model/login; the projection currently references a debug-worktree
`loam-mcp` binary and a disposable `/tmp` policy path. Pin/install an
owner-approved binary and move policy to a durable per-Desktop path before
production promotion.

## Local chat qualification

No native local chat model is exposed; the existing Yggdrasil Mac Studio model is
decision-only. The local chat qualification points at the already-qualified
local Bifrost replica + deterministic fixture receipt
`receipts/epic-mcp-ec200d692faf15ba/pi-bifrost-inference.json` (`MOCK_OK`,
usage 12/3). It is not a paid or new-provider call.

## Existing owner tasks reused

- `mcp-wit-rich-projection-1207`
- `mcp-wit-projection-p1`
- `mcp-desktop-scoped-discovery`
- `mcp-vfs-mime-1208`
- `pi-spore-mcp-1209`
- `shared-infra-soil-mcp-provider`
- `mycelium-program-vn35` (Loam canonical WIT/release)

## Blockers

- MCP/Loam owner branches remain WIP; this canary consumes the existing live
  services and does not merge those branches.
- No native local chat model; local fixture used.
- No global config or new grant was created.
