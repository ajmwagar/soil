# Pi native-tools canary receipt

Machine result: `summary.json` (`ok: true`).

Run: `KEEP=1 CANARY_OUT=... scripts/pi-native-canary.sh` on `agora-one`, 2026-12-11.
The temporary VFS root was kept outside the repository; this directory contains the
machine summary, agent logs, worktree diff before/after revoke, retained tree, managed
tool list, build-plane log, toolchain probe and leak scan.

`session-a.id` / `session-b.id` are the real Pi session identities used for the
concurrent run. `session-a.id` is the identity resumed for the append + revoke step.

No credentials were provided to the canary and the leak scan found no credential-shaped
strings. Model/provider auth came from the existing Pi profile; the canary made no login,
paid provider change, or global configuration write.
