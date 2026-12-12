# Areweyet storage projection landing blocker

Local commit: aae8c6a `feat(mycelium-yet): project canonical storage accounting`
Worktree: /home/ajmwagar/work/fpl-codex-spore-1209
Branch: feat/areweyet-storage-1212
Base: ee37517

The existing mycelium-yet Input now includes a Storage system sourced from
`vfs://projections/storage-accounting/1211/latest.json`, and capture.sh refreshes
it when that VFS projection is available. `bash -n` and the JSON shape check pass.

Landing is blocked: `git@github.com:mycelium-linux/spores.git` denies publickey,
and the canonical GitMyc forge has no `mycelium-linux/spores` refs. No remote was
invented and no blanket push was attempted. The patch is in this directory; the full bundle is in the external artifact at storage-accounting-1211/root-audit/areweyet/.
