# MCP projection canary — epic mcp-dbec2f0074b7f2ff

- started: 2026-12-11T16:05:23Z
- host: agora-one
- git: 45c1d400db6a8650fde0ec12c3cb0348ec36477c
- MCP server: http://127.0.0.1:18768/
- context: existing `mcp-vfs` Desktop grant (no new grant)

## Proven

- actual `tools/list` + `mcp.tool_list` catalog discovery
- actual `mcp.tool_call` → live image `mcp.vfs` (PNG content block)
- denied context and cross-Desktop mismatch fail closed
- projection to Pi/OpenCode config, catalog-only Codex/Claude/Theseus
- no global config, duplicate registry, blanket grant, or secret in receipts/VFS
- local chat qualification points at the already-qualified local Bifrost fixture receipt

## Blockers

- no native local chat model; local fixture used
- MCP/Loam owner merge coordination remains required for the canonical WIP branches
