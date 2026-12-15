use std::{
    fs,
    path::{Path, PathBuf},
    process::Command,
};

use soil_worktree_backup::{
    ALERT_COLLECTION, ALERT_SCHEMA, Target, alert_for, backup, emit_alert, inventory,
    read_manifest, restore,
};
use tempfile::TempDir;

fn git(root: &Path, args: &[&str]) -> String {
    let output = Command::new("git")
        .arg("-C")
        .arg(root)
        .args(args)
        .output()
        .expect("run git");
    assert!(
        output.status.success(),
        "git {}: {}",
        args.join(" "),
        String::from_utf8_lossy(&output.stderr)
    );
    String::from_utf8_lossy(&output.stdout).into_owned()
}

fn write(root: &Path, rel: &str, body: &str) {
    let path = root.join(rel);
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).unwrap();
    }
    fs::write(path, body).unwrap();
}

struct Fixture {
    _tmp: TempDir,
    base: PathBuf,
    repo: PathBuf,
    vfs: PathBuf,
    cas: PathBuf,
    records: PathBuf,
}

fn fixture() -> Fixture {
    let tmp = TempDir::new().unwrap();
    let base = tmp.path().to_path_buf();
    let repo = base.join("repo");
    let vfs = base.join("vfs");
    let cas = base.join("cas");
    let records = base.join("records");
    fs::create_dir_all(&repo).unwrap();
    git(&repo, &["init", "-q"]);
    git(&repo, &["config", "user.name", "Backup Test"]);
    git(&repo, &["config", "user.email", "backup@example.invalid"]);
    write(&repo, "tracked.txt", "base\n");
    write(&repo, "staged.txt", "base staged\n");
    write(&repo, "unstaged.txt", "base unstaged\n");
    write(&repo, "bin/run.sh", "#!/bin/sh\necho base\n");
    git(&repo, &["add", "."]);
    git(&repo, &["commit", "-qm", "base"]);
    git(&repo, &["branch", "feat/alpha"]);
    git(&repo, &["checkout", "-q", "feat/alpha"]);
    write(&repo, "tracked.txt", "feature\n");
    git(&repo, &["add", "tracked.txt"]);
    git(&repo, &["commit", "-qm", "feature"]);
    git(&repo, &["checkout", "-q", "master"]);
    Fixture {
        _tmp: tmp,
        base,
        repo,
        vfs,
        cas,
        records,
    }
}

#[test]
fn dirty_worktree_backup_restores_staged_untracked_refs_and_excludes_secrets() {
    let f = fixture();
    write(&f.repo, "staged.txt", "staged change\n");
    git(&f.repo, &["add", "staged.txt"]);
    write(&f.repo, "unstaged.txt", "unstaged change\n");
    write(&f.repo, "new-untracked.txt", "untracked change\n");
    write(&f.repo, ".env", "TOKEN=must-not-be-stored\n");
    write(&f.repo, "id_rsa", "PRIVATE KEY\n");
    write(&f.repo, "target/generated.bin", "build output\n");
    let target = Target {
        name: "local-only-managed-harness".to_string(),
        path: f.repo.clone(),
        repo: Some(f.repo.clone()),
    };
    let roots = vec![f.base.clone()];
    let report = backup(
        &target,
        &f.vfs,
        Some(&f.cas),
        &roots,
        &["alpha".to_string(), "beta".to_string()],
        "owner:avery",
        &[],
        true,
    )
    .expect("backup");
    assert!(report.dirty.staged >= 1);
    assert!(report.dirty.unstaged >= 1);
    assert!(report.dirty.untracked >= 1);
    assert!(report.excluded >= 2);
    assert!(report.bundle);

    let manifest = read_manifest(&target.name, None, &f.vfs, Some(&f.cas)).unwrap();
    assert_eq!(manifest.schema, "fpl.worktree-manifest/v1");
    assert!(manifest.files.contains_key("staged.txt"));
    assert!(manifest.files.contains_key("new-untracked.txt"));
    assert!(manifest.files["staged.txt"].staged);
    assert!(manifest.files["new-untracked.txt"].untracked);
    assert!(!manifest.files.contains_key(".env"));
    assert!(!manifest.files.contains_key("id_rsa"));
    assert!(!manifest.files.contains_key("target/generated.bin"));
    assert!(manifest.git.refs.contains_key("refs/heads/master"));
    assert!(manifest.git.refs.contains_key("refs/heads/feat/alpha"));

    let dest = f.base.join("node-b");
    let restored = restore(
        &target.name,
        None,
        &f.vfs,
        Some(&f.cas),
        &dest,
        &roots,
        "beta",
        true,
    )
    .expect("restore on authorized node");
    assert_eq!(
        fs::read_to_string(dest.join("staged.txt")).unwrap(),
        "staged change\n"
    );
    assert_eq!(
        fs::read_to_string(dest.join("unstaged.txt")).unwrap(),
        "unstaged change\n"
    );
    assert_eq!(
        fs::read_to_string(dest.join("new-untracked.txt")).unwrap(),
        "untracked change\n"
    );
    assert!(!dest.join(".env").exists());
    assert!(!dest.join("id_rsa").exists());
    assert!(restored.refs.contains_key("refs/heads/feat/alpha"));
    assert!(
        restored.base_materialized,
        "recorded base must be checked out"
    );
    assert!(
        restored.checkout_error.is_none(),
        "clean restore must not report a checkout error"
    );
    assert_eq!(
        git(&dest, &["rev-parse", "refs/heads/feat/alpha"]).trim(),
        manifest.git.refs["refs/heads/feat/alpha"]
    );
    assert!(git(&dest, &["diff", "--cached", "--name-only"]).contains("staged.txt"));

    let denied = restore(
        &target.name,
        None,
        &f.vfs,
        Some(&f.cas),
        &f.base.join("node-c"),
        &roots,
        "gamma",
        false,
    );
    assert!(denied.is_err());
}

#[test]
fn incremental_backup_and_alerts_use_existing_stores() {
    let f = fixture();
    write(&f.repo, "unstaged.txt", "first dirty\n");
    let target = Target {
        name: "managed-profile-local".to_string(),
        path: f.repo.clone(),
        repo: Some(f.repo.clone()),
    };
    let roots = vec![f.base.clone()];
    let first = backup(
        &target,
        &f.vfs,
        Some(&f.cas),
        &roots,
        &["agora-one".to_string()],
        "owner:avery",
        &[],
        true,
    )
    .unwrap();
    assert!(first.dirty.dirty());

    let second = backup(
        &target,
        &f.vfs,
        Some(&f.cas),
        &roots,
        &["agora-one".to_string()],
        "owner:avery",
        &[],
        true,
    )
    .unwrap();
    assert_eq!(
        second.previous_backup.as_deref(),
        Some(first.backup_id.as_str())
    );
    assert!(second.stats.reused_files >= 1);

    let inventory = inventory(
        std::slice::from_ref(&target),
        &f.vfs,
        Some(&f.cas),
        None,
        "agora-one",
    )
    .unwrap();
    assert!(
        inventory
            .worktrees
            .iter()
            .any(|row| row.name == "managed-profile-local")
    );
    assert!(
        inventory.worktrees[0].remote.is_none(),
        "local-only worktree must not invent a remote"
    );
    assert!(inventory.backups.contains_key("managed-profile-local"));

    let alert = alert_for(
        &target,
        &f.vfs,
        Some(&f.cas),
        "agora-one",
        24 * 60 * 60 * 1000,
    )
    .unwrap();
    assert!(alert.dirty.dirty());
    assert!(alert.reasons.iter().any(|reason| reason == "dirty"));
    assert!(!alert.unreplicated, "a fresh backup is replicated");
    assert_eq!(alert.desktop, "fpl");
    assert!(alert.project.starts_with("path:"));
    assert_eq!(alert.role, "primary");
    assert!(alert.manifest_path.is_some());
    assert!(!alert.excluded_patterns_digest.is_empty());
    assert!(!alert.event_id.is_empty());
    assert!(!alert.dedupe_key.is_empty());
    assert_eq!(alert.severity, "warning");
    assert!(alert.preserve.refs.contains_key("refs/heads/master"));
    let request = emit_alert(&alert, &f.records, "worktree-backup", None).unwrap();
    assert!(request.is_none());

    let mut host =
        soil::records_host::RecordsBookHost::open(&f.records, "worktree-backup", ALERT_COLLECTION)
            .unwrap();
    let entry = <soil::records_host::RecordsBookHost as soil::records_host::records::Host>::get(
        &mut host,
        soil::records_host::records::Key {
            collection: ALERT_COLLECTION.to_string(),
            id: "worktree/managed-profile-local".to_string(),
        },
    )
    .expect("alert record");
    assert_eq!(entry.schema, ALERT_SCHEMA);
    let stored: serde_json::Value = serde_json::from_slice(&entry.body).unwrap();
    assert_eq!(stored["target"], "managed-profile-local");

    write(&f.repo, "committed.txt", "new commit\n");
    git(&f.repo, &["add", "committed.txt"]);
    git(&f.repo, &["commit", "-qm", "move head"]);
    let stale = alert_for(
        &target,
        &f.vfs,
        Some(&f.cas),
        "agora-one",
        24 * 60 * 60 * 1000,
    )
    .unwrap();
    assert!(stale.stale);
    assert!(stale.reasons.iter().any(|reason| reason == "stale"));
}

#[test]
fn exact_index_preserves_staged_and_unstaged_same_file_and_deletions() {
    let f = fixture();
    // Add one more base file so an unstaged deletion and a staged deletion can
    // be exercised independently.
    write(&f.repo, "unstaged-delete.txt", "delete me from worktree\n");
    git(&f.repo, &["add", "unstaged-delete.txt"]);
    git(&f.repo, &["commit", "-qm", "add delete fixture"]);

    // MM: staged content differs from both HEAD and working tree.
    write(&f.repo, "tracked.txt", "staged version\n");
    git(&f.repo, &["add", "tracked.txt"]);
    write(&f.repo, "tracked.txt", "unstaged version\n");

    // AM: a staged addition that also has a later unstaged edit.
    write(&f.repo, "new-staged.txt", "staged addition\n");
    git(&f.repo, &["add", "new-staged.txt"]);
    write(&f.repo, "new-staged.txt", "staged addition plus worktree\n");

    // Staged deletion (removed from both index and worktree).
    git(&f.repo, &["rm", "-q", "bin/run.sh"]);

    // Unstaged deletion (file gone, index still points at HEAD blob).
    fs::remove_file(f.repo.join("unstaged-delete.txt")).unwrap();

    // Untracked file (must not enter the index).
    write(&f.repo, "new-untracked.txt", "untracked\n");

    let source_status = git(
        &f.repo,
        &[
            "status",
            "--porcelain=v1",
            "--untracked-files=all",
            "--no-renames",
        ],
    );
    let target = Target {
        name: "exact-index".to_string(),
        path: f.repo.clone(),
        repo: Some(f.repo.clone()),
    };
    let roots = vec![f.base.clone()];
    let report = backup(
        &target,
        &f.vfs,
        Some(&f.cas),
        &roots,
        &["node-b".to_string()],
        "owner:avery",
        &[],
        true,
    )
    .expect("backup");

    assert!(report.dirty.dirty());
    let manifest = read_manifest(&target.name, None, &f.vfs, Some(&f.cas)).unwrap();
    assert_eq!(manifest.index_version, 1);
    assert!(manifest.index.contains_key("tracked.txt"));
    assert!(manifest.index.contains_key("new-staged.txt"));
    assert!(
        manifest
            .index_deleted
            .iter()
            .any(|path| path == "bin/run.sh")
    );
    assert!(!manifest.index.contains_key("new-untracked.txt"));

    let dest = f.base.join("restored");
    let restored = restore(
        &target.name,
        None,
        &f.vfs,
        Some(&f.cas),
        &dest,
        &roots,
        "node-b",
        true,
    )
    .expect("restore exact index");
    assert!(restored.base_materialized);
    assert_eq!(restored.index_applied, 2);
    assert_eq!(restored.index_removed, 1);

    // Index content is the staged content, worktree content is the unstaged
    // content, for the same path.
    assert_eq!(git(&dest, &["show", ":tracked.txt"]), "staged version\n");
    assert_eq!(
        fs::read_to_string(dest.join("tracked.txt")).unwrap(),
        "unstaged version\n"
    );
    assert_eq!(
        git(&dest, &["show", ":new-staged.txt"]),
        "staged addition\n"
    );
    assert_eq!(
        fs::read_to_string(dest.join("new-staged.txt")).unwrap(),
        "staged addition plus worktree\n"
    );

    // Staged deletion is absent from the index; unstaged deletion remains in
    // the index while the worktree file is gone; untracked stays untracked.
    assert!(git(&dest, &["ls-files", "bin/run.sh"]).trim().is_empty());
    assert!(!dest.join("bin/run.sh").exists());
    assert_eq!(
        git(&dest, &["ls-files", "unstaged-delete.txt"]).trim(),
        "unstaged-delete.txt"
    );
    assert!(!dest.join("unstaged-delete.txt").exists());
    assert!(
        git(&dest, &["ls-files", "new-untracked.txt"])
            .trim()
            .is_empty()
    );
    assert_eq!(
        fs::read_to_string(dest.join("new-untracked.txt")).unwrap(),
        "untracked\n"
    );

    let restored_status = git(
        &dest,
        &[
            "status",
            "--porcelain=v1",
            "--untracked-files=all",
            "--no-renames",
        ],
    );
    assert_eq!(restored_status, source_status);
}
