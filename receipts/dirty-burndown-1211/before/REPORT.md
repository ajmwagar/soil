# Dirty worktree burndown

Generated: 2026-12-12T07:28:26.022Z
Dirty checkouts: **55**
Active owners: **2**

No checkout was reset, cleaned, or force-modified by this report. Active owners and protected
branches are left untouched. `review-candidate` means inactive, feature-branch work with intended
source/evidence files; an owner still runs tests and lands it through normal gates.

## Classes

| class | checkouts |
| --- | ---: |
| active-owner | 2 |
| generated-only | 8 |
| local-only-needs-remote-decision | 14 |
| needs-owner | 15 |
| protected-branch | 9 |
| review-candidate | 7 |

## Checkouts

| class | project | branch | staged/unstaged/untracked | owner | blocker / next action | path |
| --- | --- | --- | --- | --- | --- | --- |
| active-owner | mycelium-linux/soil | canvas-layout-parity | 0/1/0 | canvas-p0:1016626,canvas-p0:1388540 | owner is live; do not touch; owner commits/tests/lands | `/home/ajmwagar/src/canvas-worker-20261208/soil-wt` |
| active-owner | ajmwagar/theseus | mcp/native-soil-agents-roster | 0/3/2 | vfs-durability-v1:2656861 | owner is live; do not touch; owner commits/tests/lands | `/home/ajmwagar/src/singularity` |
| generated-only | mycelium-linux/mycelium | feat/jupyterlab-image-picker-1209 | 0/0/1 | feat/jupyterlab-image-picker-1209 | only generated artifacts; no intended source to commit | `/home/ajmwagar/src/jupyterlab-deploy-1209/recipe-published-4a8a935` |
| generated-only | mycelium-linux/fungos-vfs | pi/h3hm-binary-get | 0/0/1 | pi/h3hm-binary-get | only generated artifacts; no intended source to commit | `/home/ajmwagar/work/fungos-vfs-musl` |
| generated-only | mycelium-linux/fungos-vfs | (detached) | 0/0/1 | mycelium-linux/fungos-vfs | only generated artifacts; no intended source to commit | `/home/ajmwagar/work/fungos-vfs-musl-merged` |
| generated-only | mycelium-linux/fungos-vfs | (detached) | 0/0/1 | mycelium-linux/fungos-vfs | only generated artifacts; no intended source to commit | `/home/ajmwagar/work/fungos-vfs-musl-meta` |
| generated-only | ajmwagar/soil | feat/journals-first-class-1211 | 0/0/1 | feat/journals-first-class-1211 | only generated artifacts; no intended source to commit | `/home/ajmwagar/work/journals-first-cut-1211` |
| generated-only | ajmwagar/soil | (detached) | 0/0/2 | ajmwagar/soil | only generated artifacts; no intended source to commit | `/home/ajmwagar/work/journals-p0-kernel-recovery-1211` |
| generated-only | ajmwagar/soil-rust | feat/native-byte-digest-1211 | 0/0/1 | feat/native-byte-digest-1211 | only generated artifacts; no intended source to commit | `/home/ajmwagar/work/soil-rust-native-digest-1211` |
| generated-only | ajmwagar/soil-rust | (detached) | 0/0/1 | ajmwagar/soil-rust | only generated artifacts; no intended source to commit | `/home/ajmwagar/work/soil-rust-p0-output-1211` |
| local-only-needs-remote-decision | path:/home/ajmwagar/src/holodeck-avatar-20261009 | (detached) | 0/1/0 | path:/home/ajmwagar/src/holodeck-avatar-20261009 | no canonical remote; preserve and obtain owner remote decision | `/home/ajmwagar/src/holodeck-avatar-20261009` |
| local-only-needs-remote-decision | path:/home/ajmwagar/src/theseus-repl | agent/native-theseus-create-1211 | 0/0/2 | agent/native-theseus-create-1211 | no canonical remote; preserve and obtain owner remote decision | `/home/ajmwagar/src/theseus-repl` |
| local-only-needs-remote-decision | path:/home/ajmwagar/src/unibus-radioman-build-1790936704 | (detached) | 0/1/0 | path:/home/ajmwagar/src/unibus-radioman-build-1790936704 | no canonical remote; preserve and obtain owner remote decision | `/home/ajmwagar/src/unibus-radioman-build-1790936704` |
| local-only-needs-remote-decision | path:/home/ajmwagar/work/fpl-claude-spore-1211 | claude-code-spore-1211 | 0/0/2 | claude-code-spore-1211 | no canonical remote; preserve and obtain owner remote decision | `/home/ajmwagar/work/fpl-claude-spore-1211` |
| local-only-needs-remote-decision | path:/home/ajmwagar/work/fpl-opencode-spore-1211 | feat/opencode-spore-1211 | 0/1/11 | feat/opencode-spore-1211 | no canonical remote; preserve and obtain owner remote decision | `/home/ajmwagar/work/fpl-opencode-spore-1211` |
| local-only-needs-remote-decision | path:/home/ajmwagar/work/jupyter-soil-501257e2 | feat/jupyter-typed-execution-1209 | 0/0/4 | feat/jupyter-typed-execution-1209 | no canonical remote; preserve and obtain owner remote decision | `/home/ajmwagar/work/jupyter-soil-501257e2` |
| local-only-needs-remote-decision | path:/home/ajmwagar/work/soil-consumer-checkout | (detached) | 0/0/1 | path:/home/ajmwagar/work/soil-consumer-checkout | no canonical remote; preserve and obtain owner remote decision | `/home/ajmwagar/work/soil-consumer-checkout` |
| local-only-needs-remote-decision | path:/home/ajmwagar/work/soil-consumer-checkout4 | (detached) | 0/1/1 | path:/home/ajmwagar/work/soil-consumer-checkout4 | no canonical remote; preserve and obtain owner remote decision | `/home/ajmwagar/work/soil-consumer-checkout4` |
| local-only-needs-remote-decision | path:/home/ajmwagar/work/soil-portable-consumer | (detached) | 0/1/1 | path:/home/ajmwagar/work/soil-portable-consumer | no canonical remote; preserve and obtain owner remote decision | `/home/ajmwagar/work/soil-portable-consumer` |
| local-only-needs-remote-decision | path:/home/ajmwagar/work/theseus-telegram-pilot | pilot/telegram-sso-1209 | 0/2/2 | pilot/telegram-sso-1209 | no canonical remote; preserve and obtain owner remote decision | `/home/ajmwagar/work/theseus-telegram-pilot` |
| local-only-needs-remote-decision | path:/tmp/dag-trial-a-1209 | (detached) | 0/0/2 | path:/tmp/dag-trial-a-1209 | no canonical remote; preserve and obtain owner remote decision | `/tmp/dag-trial-a-1209` |
| local-only-needs-remote-decision | path:/tmp/dag-trial-b-1209 | (detached) | 0/0/2 | path:/tmp/dag-trial-b-1209 | no canonical remote; preserve and obtain owner remote decision | `/tmp/dag-trial-b-1209` |
| local-only-needs-remote-decision | path:/tmp/native-theseus-eng-1211 | native/complete-receipt-immutable-1211 | 3/0/0 | native/complete-receipt-immutable-1211 | no canonical remote; preserve and obtain owner remote decision | `/tmp/native-theseus-eng-1211` |
| local-only-needs-remote-decision | path:/tmp/theseus-pi-watchdog-1211 | pi/native-progress-watchdog-1211 | 0/3/0 | pi/native-progress-watchdog-1211 | no canonical remote; preserve and obtain owner remote decision | `/tmp/theseus-pi-watchdog-1211` |
| needs-owner | mycelium-linux/loam | fungos/desktop-app-platform-adapter | 0/1/0 | fungos/desktop-app-platform-adapter | no active owner or feature branch; owner triage required | `/home/ajmwagar/loam-live-activation` |
| needs-owner | mycelium-linux/mycelium | fix-topology | 0/2/0 | fix-topology | no active owner or feature branch; owner triage required | `/home/ajmwagar/mycelium` |
| needs-owner | ajmwagar/deadwax | holodeck-player-update | 0/3/0 | holodeck-player-update | no active owner or feature branch; owner triage required | `/home/ajmwagar/src/deadwax-player-update` |
| needs-owner | mycelium-linux/fungos-vfs | perf/fuse-stable-mtime | 0/1/0 | perf/fuse-stable-mtime | no active owner or feature branch; owner triage required | `/home/ajmwagar/src/fungos-vfs-pr24-perf` |
| needs-owner | mycelium-linux/mycelium | jupyter/ws-upgrade-canary-1209 | 0/1/1 | jupyter/ws-upgrade-canary-1209 | no active owner or feature branch; owner triage required | `/home/ajmwagar/src/jupyterlab-deploy-1209/mycelium-ws` |
| needs-owner | mycelium-linux/mycelium | agent/zdtu-rc-packaging | 0/0/2 | agent/zdtu-rc-packaging | no active owner or feature branch; owner triage required | `/home/ajmwagar/src/mycelium-release-gate` |
| needs-owner | infinitimeorg/infinitime | (detached) | 14/4/4 | infinitimeorg/infinitime | no active owner or feature branch; owner triage required | `/home/ajmwagar/src/pinetime/InfiniSim/.git/modules/InfiniTime` |
| needs-owner | ajmwagar/blog | (detached) | 0/0/1 | ajmwagar/blog | no active owner or feature branch; owner triage required | `/home/ajmwagar/work/avery-blog-sites-1209/blog` |
| needs-owner | ajmwagar/soil | (detached) | 0/0/1 | ajmwagar/soil | no active owner or feature branch; owner triage required | `/home/ajmwagar/work/bob-soil-d4593f743bc30fc134859e649ebdbba67b5a0949` |
| needs-owner | mycelium-linux/fungos-vfs | (detached) | 0/2/0 | mycelium-linux/fungos-vfs | no active owner or feature branch; owner triage required | `/home/ajmwagar/work/reactive-devex-vfs-20261208` |
| needs-owner | ajmwagar/soil-rust | (detached) | 0/2/0 | ajmwagar/soil-rust | no active owner or feature branch; owner triage required | `/home/ajmwagar/work/soil-service-content-type-1211` |
| needs-owner | ajmwagar/soil-rust | (detached) | 0/2/0 | ajmwagar/soil-rust | no active owner or feature branch; owner triage required | `/home/ajmwagar/work/soil-service-content-type-live-1211` |
| needs-owner | futurepresentlabs/surf | pr4 | 0/2/75 | pr4 | no active owner or feature branch; owner triage required | `/home/ajmwagar/work/surf-canonical` |
| needs-owner | ajmwagar/theseus | pr124 | 0/5/2 | pr124 | no active owner or feature branch; owner triage required | `/home/ajmwagar/work/theseus-session-resource` |
| needs-owner | ajmwagar/soil | jupyter-kernel | 0/2/1 | jupyter-kernel | no active owner or feature branch; owner triage required | `/tmp/soil-jup` |
| protected-branch | mycelium-linux/soil | main | 0/33/0 | main | protected branch has local edits; owner must move them to a feature branch | `/home/ajmwagar/soil` |
| protected-branch | openbmb/voxcpm | main | 0/7/0 | main | protected branch has local edits; owner must move them to a feature branch | `/home/ajmwagar/src/ai-voice/VoxCPM` |
| protected-branch | ajmwagar/deadwax | main | 0/2/1 | main | protected branch has local edits; owner must move them to a feature branch | `/home/ajmwagar/src/deadwax` |
| protected-branch | path:/home/ajmwagar/src/fpl/surf | master | 0/13/3 | master | protected branch has local edits; owner must move them to a feature branch | `/home/ajmwagar/src/fpl/surf` |
| protected-branch | path:/home/ajmwagar/src/holodeck | main | 0/3/7 | main | protected branch has local edits; owner must move them to a feature branch | `/home/ajmwagar/src/holodeck` |
| protected-branch | path:/home/ajmwagar/src/jupyterlab-deploy-1209 | master | 0/3/170 | master | protected branch has local edits; owner must move them to a feature branch | `/home/ajmwagar/src/jupyterlab-deploy-1209` |
| protected-branch | infinitimeorg/infinisim | main | 0/2/1 | main | protected branch has local edits; owner must move them to a feature branch | `/home/ajmwagar/src/pinetime/InfiniSim` |
| protected-branch | ajmwagar/soil | master | 363/0/0 | master | protected branch has local edits; owner must move them to a feature branch | `/home/ajmwagar/src/soil-jupyter-source.git` |
| protected-branch | path:/home/ajmwagar/work/h3hm-resume-1211/run/A/work | master | 1/1/3 | master | protected branch has local edits; owner must move them to a feature branch | `/home/ajmwagar/work/h3hm-resume-1211/run/A/work` |
| review-candidate | mycelium-linux/fungos-vfs | pi/vfs-quic-metadata-only | 0/1/1 | pi/vfs-quic-metadata-only | inactive feature branch; owner review/tests/land required | `/home/ajmwagar/src/fungos-vfs-arch` |
| review-candidate | ajmwagar/soil | pi/soil-process | 0/0/2 | pi/soil-process | inactive feature branch; owner review/tests/land required | `/home/ajmwagar/src/fungOS/soil` |
| review-candidate | mycelium-linux/records | pi/sync-materialization-ack | 0/1/0 | pi/sync-materialization-ack | inactive feature branch; owner review/tests/land required | `/home/ajmwagar/src/records-sync-review` |
| review-candidate | ajmwagar/soil | feat/jupyter-loam-image-attach-1209 | 0/0/2 | feat/jupyter-loam-image-attach-1209 | inactive feature branch; owner review/tests/land required | `/home/ajmwagar/src/soil-jupyter-kernel-1209` |
| review-candidate | ajmwagar/soil | feat/mu-gallery-canonical-1209 | 0/4/8 | feat/mu-gallery-canonical-1209 | inactive feature branch; owner review/tests/land required | `/home/ajmwagar/src/soil-mu-gallery-canonical-1209` |
| review-candidate | ajmwagar/soil | feat/mu-integrated-observatory-1211 | 0/3/4 | feat/mu-integrated-observatory-1211 | inactive feature branch; owner review/tests/land required | `/home/ajmwagar/work/mu-integrated-observatory-1211` |
| review-candidate | ajmwagar/soil-rust | feat/soil-service-1211 | 0/6/0 | feat/soil-service-1211 | inactive feature branch; owner review/tests/land required | `/home/ajmwagar/work/soil-service-1211` |
