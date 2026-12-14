# soil-dev-mcp provider registration

`provider.example.json` is a `unibus-mcp` provider entry for the existing
dev-only provider pattern, the same shape as `mcp-studio.json`:

```sh
unibus-mcp publish deploy/soil-dev-mcp/provider.example.json
```

It is an **example**, not a deployed registration. Two things are deliberately
not claimed:

1. **Not attached to `mcp.fpl.dev/mcp`.** `unibus-mcp`'s HTTP provider client
   does not forward an `authorization` header to an upstream endpoint
   (`crates/unibus-mcp/src/http.rs`, `post`). A bearer-token endpoint therefore
   cannot be reached through the aggregator without a bridge change. The better
   fix is a unix-socket transport with peer credentials, which also removes the
   token entirely.
2. **Tool classes are not per-subject scopes.** `mutation_overrides` classifies a
   tool; it does not authorise a caller. The exact-tool grant surface already
   exists (`_meta.unibus_authorization`, `crates/unibus-mcp/src/authorization.rs`);
   the follow-up is to map the verified grant subject/tool to `soil-dev-mcp`'s
   `Perms` and remove the static token table.

Until then the endpoint is loopback-only and tested directly; see
`docs/soil-dev-mcp-canary.md`.

## Running the image server

```sh
cargo run --release -p soil-lang --bin soil-dev-mcp -- \
  --source /path/to/dev/image.soil \
  --listen 127.0.0.1:8801 \
  --subjects-file /path/to/subjects.json   # chmod 600 \
  --audit /path/to/soil-dev-audit.jsonl \
  --receipt-dir /path/to/receipts \
  --enable-apply                            # only on a disposable dev image
```

Keep `--enable-apply` off except on a disposable dev image. A supervisor
(systemd/launchd) should own the process, the working directory, and a memory
rlimit; the binary itself does not pretend to cap memory.
