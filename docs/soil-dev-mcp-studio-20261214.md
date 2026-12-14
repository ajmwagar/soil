# Native Soil MCP endpoint on Studio — 2026-12-14

Status: **qualified independent native endpoint deployed on Studio; not a proxy
to Agora-One; no public ingress or anycast lease was changed.**

## Source and build

```text
branch  pi/native-mcp-studio-recovery
base    feat/soil-dev-mcp-native-media (a5cacb4f)
source  crates/soil-lang/src/bin/soil-dev-mcp.rs
build   cargo build --release -p soil-lang --bin soil-dev-mcp
target  aarch64-apple-darwin
```

The build ran locally on Studio with the target directory on the external data
volume; no Agora worktree was modified. The binary is the existing native Soil
image MCP server, not the Node compatibility connector.

## Deployment

```text
LaunchAgent  ~/Library/LaunchAgents/dev.fpl.soil-native-mcp.plist
label        dev.fpl.soil-native-mcp
binary       ~/.local/bin/soil-dev-mcp
instance     studio-native-mcp
endpoint     http://127.0.0.1:18811/mcp
health       http://127.0.0.1:18811/healthz
source       ~/.local/share/soil/native-mcp/image.soil
audit        ~/.local/share/soil/native-mcp/audit.jsonl
receipts     ~/.local/share/soil/native-mcp/receipts/
subjects     ~/.config/soil-native-mcp/subjects.json (0600)
```

The deployed image is a pure Soil runtime with no Records/VFS host grants and
`--enable-apply` off. The only local authorization is a loopback bearer secret
for one `read,eval` subject (0600), not a fleet credential or a new grant.

## Qualified path

```text
GET /healthz                                 200, instance/revision/uptime
POST /mcp without bearer                     401
initialize with bearer                       2025-03-26 / soil-dev-mcp 0.1.0
tools/list                                   23 tools, incl. soil_dispatch,
                                             soil_receipt, inspect/eval/stage
soil_dev_inspect                             grants [], apply_enabled false
soil_dev_eval (main)                         typed value ["answer",42];
                                             text "(:answer 42)"
soil_dispatch(key, (main))                   completed, executed true
same key again                               replayed true, executed false
service restart (launchctl kickstart -k)     health 200; receipt completed,
                                             same_process false; replay true
```

A bounded fixture also crashed the server while a dispatch intent was being
evaluated. After restart the same key reconciled as `uncertain` with only the
`accepted` event, and a replay did not execute again. Unit tests for the receipt
journal pass 7/7; the existing `soil_dev_mcp` integration suite passes 9/9.

## Not published / blockers

- **No anycast or Unibus provider lease.** The endpoint is loopback-only and the
  existing `unibus-mcp` HTTP provider client does not forward a per-provider
  authorization header. Publishing would need an owner decision and a provider
  configuration that carries the local token without copying it into argv.
- **No public ingress change.** `mcp.fpl.dev` and the existing Studio MCP
  services were left untouched.
- **Canonical Records/VFS are not granted to this endpoint.** The server supports
  `--records-root`/`--vfs-root`, but opening them also grants `soil:records` and
  `soil:vfs-mut` to evaluation. That is a wider authority than a harmless
  dispatch needs, so this deployment stays pure. A read-only canonical
  Records/VFS qualification is a separate owner decision.
- **The WIT image-projection Spore candidate is not the deployed path.** The
  Studio-installed `loamd` has no `loam:image-project` host primitive. Using the
  Agora candidate (`soil-mcp-service-content-type-live-1211`, module sha256
  `79f07a86962098f8724123249e9944c3dccbc780cc0db37a883d1eac7b6029f4`) requires
  the Loam owner to install/pin a `loamd` that includes `8db662f`/`a9c7f19` and
  authorize the service package. That is the exact owner action for the
  canonical WIT-to-MCP transport; this receipt does not claim it.
