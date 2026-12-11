# GitMyc receive-pack transport fix

Worktree: `/home/ajmwagar/work/gitmyc-transport-1211`  
Branch: `feat/gitmyc-transport-1211`  
Base: `d4593f7` (`pi/soil-process`)  
Task lane: GitMyc parser/receive-pack transport defects.

## Defects fixed

`crates/soil-gitmyc/src/serve.rs` now parses a receive-pack body as a bounded
pkt-line stream instead of assuming it starts with a ref command.

- Valid `shallow <oid>\n` and `unshallow <oid>\n` declarations before the first
  command are accepted; the line ending is required and the oid must be a commit
  id.
- A flush-only request (`0000`) is a valid no-op negotiation. It still requires a
  write capability and returns a well-formed empty `report-status` envelope
  instead of `400`.
- A pack with no command list is refused, not treated as a no-op.
- Old/new values must be commit ids; refs must pass the existing plausible-ref
  check.
- Malformed lengths, truncated pkt-lines, malformed shallow lines, late shallow
  lines, and absent flush all fail closed as `400`.
- Strict per-ref `claims.allows_write()` and protected-ref policy checks remain
  in front of every non-empty command list. There is no capability bypass.

## Regression tests

```text
CARGO_TARGET_DIR=/home/ajmwagar/work/gitmyc-transport-target cargo test -p soil-gitmyc --lib
test result: ok. 59 passed; 0 failed
```

New parser tests cover shallow+command+pack, shallow-only/empty flush no-op,
malformed shallow declarations, late shallow, invalid old/new, pack-without-
commands, and the existing truncated/no-flush cases.

## Actual disposable canary

`scripts/gitmyc-transport-canary.sh` starts a disposable `gitmycd` with temporary
refs/pulls stores against the real `ajmwagar/factory-demo` upstream. It uses the
existing GitMyc key and upstream token file; the script never reads or prints
credential bytes.

Result: `receipts/gitmyc-transport-canary/summary.json` → **`ok: true`**

- full-repo push to a disposable branch
- `--depth=1` shallow clone and push from that clone
- unauthorized ref denied (capability wrote only `alfalfa/*`)
- flush-only negotiation: HTTP 200, `unpack ok`
- malformed packet: HTTP 400
- deletion of both disposable branches; verified absent

All created disposable branches were deleted. No protected ref, production
service, global config, or live GitMyc service was changed by the canary.

## Rollout boundary

The fix is qualified only against the disposable service instance. The live
`gitmyc.service` must not be restarted or rolled until the owner reviews this
branch and the one-time live rollout is authorized.
