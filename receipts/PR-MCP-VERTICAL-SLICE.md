# PR: Managed MCP capability projection — epic mcp-dbec2f0074b7f2ff

Epic: `mcp-dbec2f0074b7f2ff`  
Branch: `feat/epic-mcp-dbec2f0074b7f2ff`  
Worktree: `/home/ajmwagar/work/loki-inference-connections-1211`

## Summary

Adds `tools/mcp-projection.mjs` and a real-service canary for:

- discovery from the existing MCP `tools/list` and `mcp.tool_list`
- scoped live-image `mcp.tool_call` → `mcp.vfs`
- reuse of the existing Desktop context/grant (`mcp-vfs`, principal
  `avery@fpl.dev`, Desktop `fpl`)
- projection to Pi/OpenCode; catalog-only Codex/Claude/Theseus
- no duplicate MCP or credential registry, no global config, no blanket grant

## Evidence

`receipts/mcp-mcp-dbec2f0074b7f2ff/`:

- `discover.json` — 15 actual MCP tools, canonical `mcp.tool_list`/`mcp.tool_call`
  live-image wrappers
- `live-image-call.json` — actual image block, 67 bytes, sha256 `57a7996b...`
- `denied-call.json` — denied image context
- `cross-desktop.json` — Desktop mismatch fails closed
- `project.json` — Pi/OpenCode config, catalog-only others, no new grant
- `projection-pi.json`, `projection-opencode.json`
- `local-chat-qualification.json` — points at the already-qualified local
  Bifrost fixture chat receipt
- `mcp-summary.json`, `leak-scan.txt`, `tests.txt`, `SHA256SUMS`

Tests: **48/48 pass** in the canonical worktree.

## Blocks / notes

- MCP/Loam owner WIP branches not force-merged; live services consumed as-is.
- No native local chat model; local Bifrost fixture used.
- No provider login, paid call, global config, duplicate registry, or blanket
  grant.
