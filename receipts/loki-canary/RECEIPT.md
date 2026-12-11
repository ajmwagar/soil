# Loki unified inference connection manager canary

- started: 2026-12-11T15:35:10Z
- host: agora-one
- git: d9a38e86f4a9e8dd2538439e7c00d441d0050c0b
- disposable root: /tmp/loki-connections-canary.XlM977
- VFS: /home/ajmwagar/.local/bin/fungos-vfs
- fixture: explicit local OpenAI/UMIE/Yggdrasil fixture on 127.0.0.1

## Result

`canary-summary.json` is the machine-readable result.

## Proven

- Desktop-scoped add/list/test/update/revoke for API-key and self-hosted connections
- endpoint trust/SSRF denial for metadata, private external DNS, and unauthorized custom endpoints
- official account consent request -> grant -> connection status, with no provider token replay
- UMIE and Yggdrasil catalog normalization with health/context/hardware placement/capacity/capability
- model projection to Pi/OpenCode config and catalog-only Codex/Claude/Theseus
- actual deterministic inference through Pi and OpenCode using the projected env-held key
- manager inference fallback, normalized content-free usage, and revoke/reprojection
- no fixture key, credential key, bearer value, or private key in receipts or VFS

## Files

- `tests.txt`: full lane suite
- `host-discovery.json`: DGX Spark absent; fixture used
- `actual-self-hosted-inference.json`: Mac Studio Qwen decision model check
- `pi-inference.json`, `opencode-inference.json`: sanitized harness receipts
- `mock-requests.jsonl`: fixture request log without prompts or credentials
- `leak-scan.txt`: receipt/VFS leak scan

## Gaps

- no healthy DGX Spark text model discovered; explicit fixture used
- OpenRouter/OpenCodeGo/OpenAI/Anthropic external calls were not made (no paid calls, no new account consent)
- live Geode secret resolution was not exercised; env-held fixture key used for the canary
- no global harness config was written; projection is per-Desktop and opt-in
