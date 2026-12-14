//! Recoverable dirty-worktree backups and state alerts.
//!
//! This is an orchestration layer over stores that already exist:
//!
//! * content and manifests live in a normal `fungos-vfs` root;
//! * alert records live in the existing `soil:records` book;
//! * notifications use the existing Unibus client when configured.
//!
//! It deliberately does not create a second VFS, Records store, or registry.
//! A backup never discards or publishes working-tree changes. Git objects that
//! only exist locally are carried as a bundle, so refs can be restored, not just
//! files.

use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::{Path, PathBuf},
    process::Command,
    sync::atomic::{AtomicU64, Ordering},
    time::{SystemTime, UNIX_EPOCH},
};

use anyhow::{Context, Result, anyhow, bail};
use fungos_vfs::{ContentId, Expect, FileEntry, NodeRole, Vfs};
use globset::{Glob, GlobSet, GlobSetBuilder};
use rusqlite::{Connection, OpenFlags};
use serde::{Deserialize, Serialize};
use soil::records_host::{RecordsBookHost, records};

pub const BACKUP_SCHEMA: &str = "fpl.worktree-backup/v1";
pub const MANIFEST_SCHEMA: &str = "fpl.worktree-manifest/v1";
pub const ALERT_SCHEMA: &str = "fpl.worktree-alert/v1";
pub const ALERT_COLLECTION: &str = "worktree-alerts";
pub const ALERT_KIND: &str = "worktree.backup.alert.v1";

/// Default path globs that are secrets, not source. A caller may add patterns,
/// but the built-in list is always applied.
pub const BUILD_GLOBS: &[&str] = &[
    "target/",
    "target/**",
    "**/target/**",
    "node_modules/",
    "node_modules/**",
    "**/node_modules/**",
    ".venv/",
    ".venv/**",
    "**/.venv/**",
    "dist/",
    "dist/**",
    "**/dist/**",
    "build/",
    "build/**",
    "**/build/**",
    ".cache/",
    ".cache/**",
    "**/.cache/**",
    ".next/",
    ".next/**",
    "**/.next/**",
    "vendor/",
    "vendor/**",
    "**/vendor/**",
    "*.pyc",
    "**/__pycache__/**",
];

pub const SECRET_GLOBS: &[&str] = &[
    ".env",
    ".env.*",
    "**/.env",
    "**/.env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_ed25519*",
    "**/.ssh/**",
    "**/.aws/**",
    "**/.gnupg/**",
    "**/.git-credentials",
    "**/credentials",
    "**/secrets/**",
    "*.token",
    "*.secret",
    "*.kdbx",
    "*.age",
];

/// One worktree to include in an inventory or backup.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Target {
    pub name: String,
    pub path: PathBuf,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub repo: Option<PathBuf>,
}

/// Git's view of one target, plus the state a UI needs.
#[derive(Clone, Debug, Serialize, Deserialize, Default)]
pub struct WorktreeState {
    pub name: String,
    pub path: PathBuf,
    pub repo: Option<PathBuf>,
    pub branch: Option<String>,
    pub head: Option<String>,
    pub remote: Option<String>,
    pub staged: usize,
    pub unstaged: usize,
    pub untracked: usize,
    pub conflicts: usize,
    pub refs: BTreeMap<String, String>,
    pub gitmyc_refs: BTreeMap<String, String>,
}

/// One staged index entry that differs from the recorded HEAD tree. The blob
/// bytes live in VFS so a restore can reconstruct the exact Git index without
/// needing the source repository's object database. This keeps a staged
/// addition or modification distinct from the working-tree bytes, including
/// when the same path has both staged and unstaged changes.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct IndexEntry {
    /// Git mode in octal form (for example 0o100644 for a regular file).
    pub mode: u32,
    /// Git blob object id the index entry names.
    pub oid: String,
    /// VFS content id of the same blob bytes.
    pub content_id: String,
    pub size: u64,
}

/// A file recorded in a backup. `content_id` is absent only for a deletion.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct FileRecord {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub content_id: Option<String>,
    pub size: u64,
    pub mode: u32,
    /// The index column from `git status` (`M`, `A`, `D`, `?`, ...).
    pub index_status: String,
    /// The worktree column from `git status`.
    pub worktree_status: String,
    pub staged: bool,
    pub untracked: bool,
    pub deleted: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
pub struct Stats {
    pub tracked_candidates: usize,
    pub stored_files: usize,
    pub reused_files: usize,
    pub excluded_files: usize,
    pub bytes_read: u64,
    pub bytes_written: u64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Acl {
    pub owner: String,
    pub allow_nodes: Vec<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct GitBundle {
    pub content_id: String,
    pub size: u64,
    pub refs: BTreeMap<String, String>,
    #[serde(default)]
    pub partial: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Manifest {
    pub schema: String,
    pub backup_id: String,
    pub created_at_ms: u64,
    pub target: Target,
    pub acl: Acl,
    pub git: WorktreeState,
    pub previous: Option<String>,
    pub files: BTreeMap<String, FileRecord>,
    /// Exact staged index changes relative to `git.head`. Present when
    /// `index_version >= 1`; older manifests deserialize with an empty map and
    /// keep the legacy restore behaviour.
    #[serde(default)]
    pub index: BTreeMap<String, IndexEntry>,
    /// Paths present in HEAD but absent from the index (staged deletions).
    #[serde(default)]
    pub index_deleted: Vec<String>,
    /// 1 means `index`/`index_deleted` are authoritative exact-index state.
    #[serde(default)]
    pub index_version: u32,
    pub excluded: Vec<ExcludedPath>,
    #[serde(default)]
    pub excluded_patterns_digest: String,
    #[serde(default)]
    pub replicas: Vec<String>,
    pub bundle: Option<GitBundle>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bundle_error: Option<String>,
    pub stats: Stats,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct ExcludedPath {
    pub path: String,
    pub reason: String,
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
pub struct BackupReport {
    pub schema: String,
    pub target: String,
    pub backup_id: String,
    pub manifest_path: String,
    pub previous_backup: Option<String>,
    pub stats: Stats,
    pub dirty: DirtyCounts,
    pub excluded: usize,
    pub bundle: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bundle_error: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
pub struct DirtyCounts {
    pub staged: usize,
    pub unstaged: usize,
    pub untracked: usize,
    pub conflicts: usize,
}

impl DirtyCounts {
    pub fn dirty(&self) -> bool {
        self.staged + self.unstaged + self.untracked + self.conflicts > 0
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RestoreReport {
    pub schema: String,
    pub target: String,
    pub backup_id: String,
    pub destination: PathBuf,
    pub node: String,
    pub files_written: usize,
    pub files_removed: usize,
    pub refs: BTreeMap<String, String>,
    pub staged: usize,
    #[serde(default)]
    pub index_applied: usize,
    #[serde(default)]
    pub index_removed: usize,
    pub bundle: bool,
    #[serde(default)]
    pub base_materialized: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub checkout_error: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
pub struct Preserve {
    pub staged: usize,
    pub untracked: usize,
    pub refs: BTreeMap<String, String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Alert {
    pub schema: String,
    pub target: String,
    pub node: String,
    pub state: String,
    pub reasons: Vec<String>,
    pub dirty: DirtyCounts,
    pub head: Option<String>,
    pub branch: Option<String>,
    pub last_backup: Option<String>,
    pub backup_age_ms: Option<u64>,
    pub unreplicated: bool,
    pub stale: bool,
    pub emitted_at_ms: u64,

    // Join keys for the Desktop repository projection. It keys on
    // (device, desktop, project, path) and reads this record; no second store.
    pub desktop: String,
    pub project: String,
    pub path: PathBuf,
    pub role: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub worktree_id: Option<String>,

    // Snapshot/backup facts.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub backup_id: Option<String>,
    pub backup_complete: bool,
    pub bundle_partial: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub bundle_error: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub manifest_path: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub last_backup_at_ms: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub last_replicated_at_ms: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub lag_ms: Option<u64>,
    pub replicas: Vec<String>,
    pub acl_scope: String,

    // Exclusion summary; never the excluded contents.
    pub excluded_count: usize,
    pub excluded_reasons: Vec<String>,
    pub excluded_patterns_digest: String,

    pub preserve: Preserve,

    // Event envelope for Unibus/projection.
    pub event_id: String,
    pub dedupe_key: String,
    pub severity: String,
    pub kind: String,
    pub first_seen_ms: u64,
    pub last_seen_ms: u64,
    pub message: String,
}

#[derive(Clone, Debug, Default)]
pub struct AlertContext<'a> {
    pub desktop: &'a str,
    pub project: Option<&'a str>,
    pub role: Option<&'a str>,
    pub worktree_id: Option<&'a str>,
    pub replicas: &'a [String],
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct InventoryReport {
    pub schema: String,
    pub node: String,
    pub worktrees: Vec<WorktreeState>,
    pub backups: BTreeMap<String, BackupIndex>,
    pub gitmyc_refs: BTreeMap<String, BTreeMap<String, String>>,
    pub warnings: Vec<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
pub struct BackupIndex {
    pub backups: usize,
    pub latest_id: Option<String>,
    pub latest_manifest: Option<String>,
}

static BUNDLE_SEQ: AtomicU64 = AtomicU64::new(0);

fn now_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as u64
}

fn git(path: &Path, args: &[&str]) -> Result<String> {
    let output = Command::new("git")
        .arg("-C")
        .arg(path)
        .args(args)
        .output()
        .with_context(|| format!("run git {} in {}", args.join(" "), path.display()))?;
    if !output.status.success() {
        bail!(
            "git {}: {}",
            args.join(" "),
            String::from_utf8_lossy(&output.stderr).trim()
        );
    }
    Ok(String::from_utf8_lossy(&output.stdout).into_owned())
}

fn git_bytes(path: &Path, args: &[&str]) -> Result<Vec<u8>> {
    let output = Command::new("git")
        .arg("-C")
        .arg(path)
        .args(args)
        .output()
        .with_context(|| format!("run git {} in {}", args.join(" "), path.display()))?;
    if !output.status.success() {
        bail!(
            "git {}: {}",
            args.join(" "),
            String::from_utf8_lossy(&output.stderr).trim()
        );
    }
    Ok(output.stdout)
}

fn hash_object_stdin(root: &Path, bytes: &[u8]) -> Result<String> {
    use std::io::Write as _;
    use std::process::Stdio;
    let mut child = Command::new("git")
        .arg("-C")
        .arg(root)
        .args(["hash-object", "-w", "--stdin"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .with_context(|| format!("spawn git hash-object in {}", root.display()))?;
    child
        .stdin
        .as_mut()
        .context("git hash-object stdin")?
        .write_all(bytes)?;
    let output = child.wait_with_output()?;
    if !output.status.success() {
        bail!(
            "git hash-object: {}",
            String::from_utf8_lossy(&output.stderr).trim()
        );
    }
    Ok(String::from_utf8_lossy(&output.stdout).trim().to_string())
}

fn slug(value: &str) -> String {
    let mut out = String::new();
    for ch in value.chars() {
        if ch.is_ascii_alphanumeric() || ch == '-' || ch == '_' {
            out.push(ch);
        } else {
            out.push('-');
        }
    }
    let out = out.trim_matches('-').to_string();
    if out.is_empty() {
        "worktree".to_string()
    } else {
        out
    }
}

fn canonical(path: &Path) -> Result<PathBuf> {
    fs::canonicalize(path).with_context(|| format!("canonicalize {}", path.display()))
}

fn canonical_allow_missing(path: &Path) -> Result<PathBuf> {
    let mut suffix = Vec::new();
    let mut cursor = path;
    loop {
        if cursor.exists() {
            let mut base = canonical(cursor)?;
            for part in suffix.iter().rev() {
                base.push(part);
            }
            return Ok(base);
        }
        let Some(name) = cursor.file_name() else {
            bail!("{} has no existing ancestor", path.display());
        };
        suffix.push(name.to_os_string());
        cursor = cursor.parent().unwrap_or(Path::new("."));
    }
}

fn under(path: &Path, roots: &[PathBuf]) -> bool {
    roots.iter().any(|root| {
        if path.starts_with(root) {
            return true;
        }
        // A caller may name a symlinked root (for example /var on macOS while
        // the working tree canonicalizes to /private/var). Compare canonical
        // paths so the authorization boundary is not host-path dependent.
        canonical(root)
            .or_else(|_| canonical_allow_missing(root))
            .is_ok_and(|resolved| path.starts_with(resolved))
    })
}

fn validate_relative(path: &str) -> Result<PathBuf> {
    let path = Path::new(path);
    if path.is_absolute()
        || path
            .components()
            .any(|part| matches!(part, std::path::Component::ParentDir))
        || path.as_os_str().is_empty()
    {
        bail!("unsafe relative path {path:?}");
    }
    Ok(path.to_path_buf())
}

fn secret_set(extra: &[String]) -> Result<GlobSet> {
    let mut builder = GlobSetBuilder::new();
    for pattern in SECRET_GLOBS {
        builder.add(Glob::new(pattern).with_context(|| format!("bad secret glob {pattern}"))?);
    }
    for pattern in extra {
        builder.add(Glob::new(pattern).with_context(|| format!("bad secret glob {pattern}"))?);
    }
    builder.build().context("build secret glob set")
}

fn build_set() -> Result<GlobSet> {
    let mut builder = GlobSetBuilder::new();
    for pattern in BUILD_GLOBS {
        builder.add(Glob::new(pattern).with_context(|| format!("bad build glob {pattern}"))?);
    }
    builder.build().context("build build/cache glob set")
}

fn secret_match(set: &GlobSet, rel: &str) -> bool {
    set.is_match(rel)
}

fn status_entries(root: &Path) -> Result<Vec<(String, char, char)>> {
    let listing = git(
        root,
        &[
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--no-renames",
        ],
    )?;
    let mut entries = Vec::new();
    for entry in listing.split('\0') {
        if entry.len() < 4 {
            continue;
        }
        let mut chars = entry.chars();
        let x = chars.next().unwrap_or(' ');
        let y = chars.next().unwrap_or(' ');
        let rest: String = entry.chars().skip(3).collect();
        entries.push((rest, x, y));
    }
    Ok(entries)
}

fn refs(root: &Path) -> BTreeMap<String, String> {
    let mut out = BTreeMap::new();
    if let Ok(text) = git(root, &["show-ref", "--heads", "--tags"]) {
        for line in text.lines() {
            if let Some((sha, name)) = line.split_once(' ') {
                out.insert(name.to_string(), sha.to_string());
            }
        }
    }
    out
}

fn remote(root: &Path) -> Option<String> {
    git(root, &["config", "--get", "remote.origin.url"])
        .ok()
        .map(|value| value.trim().to_string())
        .filter(|value| !value.is_empty())
}

fn worktree_state(target: &Target) -> Result<WorktreeState> {
    let path = canonical(&target.path)?;
    let top = PathBuf::from(git(&path, &["rev-parse", "--show-toplevel"])?.trim());
    let branch = git(&top, &["rev-parse", "--abbrev-ref", "HEAD"])
        .ok()
        .map(|value| {
            let value = value.trim().to_string();
            if value == "HEAD" { None } else { Some(value) }.unwrap_or_default()
        })
        .filter(|value| !value.is_empty());
    let head = git(&top, &["rev-parse", "HEAD"])
        .ok()
        .map(|value| value.trim().to_string());
    let entries = status_entries(&top)?;
    let mut counts = DirtyCounts::default();
    for (_, x, y) in &entries {
        if *x == '?' && *y == '?' {
            counts.untracked += 1;
            continue;
        }
        if *x == 'U' || *y == 'U' || (*x == 'A' && *y == 'A') || (*x == 'D' && *y == 'D') {
            counts.conflicts += 1;
            continue;
        }
        if *x != ' ' {
            counts.staged += 1;
        }
        if *y != ' ' {
            counts.unstaged += 1;
        }
    }
    Ok(WorktreeState {
        name: target.name.clone(),
        path: top.clone(),
        repo: target.repo.clone().or_else(|| Some(top.clone())),
        branch,
        head,
        remote: remote(&top),
        staged: counts.staged,
        unstaged: counts.unstaged,
        untracked: counts.untracked,
        conflicts: counts.conflicts,
        refs: refs(&top),
        gitmyc_refs: BTreeMap::new(),
    })
}

/// Enumerate every worktree of each path/repo. Duplicate paths are collapsed.
pub fn inventory(
    targets: &[Target],
    vfs_root: &Path,
    cas: Option<&Path>,
    gitmyc_refs: Option<&Path>,
    node: &str,
) -> Result<InventoryReport> {
    let mut seen = BTreeSet::new();
    let mut worktrees = Vec::new();
    let mut warnings = Vec::new();
    for target in targets {
        let root = canonical(&target.path)?;
        let listing = git(&root, &["worktree", "list", "--porcelain"])?;
        let mut current: Option<PathBuf> = None;
        for line in listing.lines() {
            if let Some(path) = line.strip_prefix("worktree ") {
                if let Some(previous) = current.take()
                    && seen.insert(previous.clone())
                {
                    if !previous.is_dir() {
                        warnings.push(format!(
                            "worktree metadata points at missing path {}",
                            previous.display()
                        ));
                        continue;
                    }
                    let name = if canonical(&previous).ok().as_ref() == Some(&root) {
                        target.name.clone()
                    } else {
                        previous
                            .file_name()
                            .unwrap_or_default()
                            .to_string_lossy()
                            .into_owned()
                    };
                    let state = worktree_state(&Target {
                        name,
                        path: previous,
                        repo: Some(root.clone()),
                    })?;
                    worktrees.push(state);
                }
                current = Some(PathBuf::from(path));
            }
        }
        if let Some(previous) = current
            && seen.insert(previous.clone())
        {
            if !previous.is_dir() {
                warnings.push(format!(
                    "worktree metadata points at missing path {}",
                    previous.display()
                ));
                continue;
            }
            let name = if canonical(&previous).ok().as_ref() == Some(&root) {
                target.name.clone()
            } else {
                previous
                    .file_name()
                    .unwrap_or_default()
                    .to_string_lossy()
                    .into_owned()
            };
            let state = worktree_state(&Target {
                name,
                path: previous,
                repo: Some(root.clone()),
            })?;
            worktrees.push(state);
        }
    }
    let vfs = Vfs::open_with(vfs_root, NodeRole::Full, cas)?;
    let mut backups = BTreeMap::new();
    for entry in vfs.list("backups")? {
        let parts: Vec<&str> = entry.path.split('/').collect();
        if parts.len() >= 3 {
            let name = parts[1].to_string();
            let index = backups.entry(name).or_insert_with(BackupIndex::default);
            index.backups += 1;
            if parts.last() == Some(&"manifest.json") {
                index.latest_manifest = Some(entry.path.clone());
            }
        }
    }
    let mut gitmyc = BTreeMap::new();
    if let Some(path) = gitmyc_refs
        && path.exists()
    {
        let conn = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        let mut stmt = conn.prepare("SELECT repo,name,sha FROM refs ORDER BY repo,name")?;
        let rows = stmt.query_map([], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, String>(2)?,
            ))
        })?;
        for row in rows {
            let (repo, name, sha) = row?;
            gitmyc
                .entry(repo)
                .or_insert_with(BTreeMap::new)
                .insert(name, sha);
        }
    }
    Ok(InventoryReport {
        schema: "fpl.worktree-inventory/v1".to_string(),
        node: node.to_string(),
        worktrees,
        backups,
        gitmyc_refs: gitmyc,
        warnings,
    })
}

fn latest_manifest(vfs: &mut Vfs, name: &str) -> Result<Option<Manifest>> {
    let path = format!("backups/{}/latest.json", slug(name));
    match vfs.get(&path) {
        Ok(bytes) => Ok(Some(
            serde_json::from_slice(&bytes).with_context(|| format!("decode {path}"))?,
        )),
        Err(fungos_vfs::VfsError::NotFound(_)) => Ok(None),
        Err(error) => Err(error.into()),
    }
}

fn put_manifest(vfs: &mut Vfs, manifest: &Manifest) -> Result<(String, u64)> {
    let bytes = serde_json::to_vec_pretty(manifest)?;
    let id = ContentId::from_bytes(&bytes).to_string();
    let base = format!(
        "backups/{}/{}",
        slug(&manifest.target.name),
        manifest.backup_id
    );
    let path = format!("{base}/manifest.json");
    let existing = vfs.file(&path)?;
    if existing
        .as_ref()
        .is_some_and(|entry| entry.content_id.to_string() == id)
    {
        let _ = vfs.put(
            &format!("backups/{}/latest.json", slug(&manifest.target.name)),
            &bytes,
            "application/json",
            Expect::Any,
        )?;
        return Ok((id, 0));
    }
    vfs.put(&path, &bytes, "application/json", Expect::Any)?;
    vfs.put(
        &format!("backups/{}/latest.json", slug(&manifest.target.name)),
        &bytes,
        "application/json",
        Expect::Any,
    )?;
    Ok((id, bytes.len() as u64))
}

/// Capture the exact staged index delta against HEAD. Only paths whose index
/// entry differs from HEAD are stored; clean paths are already recreated by a
/// checkout of the recorded head. Blob bytes are written into VFS separately
/// from working-tree bytes so staged and unstaged content for the same path do
/// not overwrite each other.
fn index_snapshot(
    root: &Path,
    vfs: &mut Vfs,
    target_slug: &str,
    secret: &GlobSet,
    build: &GlobSet,
    stats: &mut Stats,
) -> Result<(BTreeMap<String, IndexEntry>, Vec<String>)> {
    let head_listing = git_bytes(root, &["ls-tree", "-r", "-z", "--full-tree", "HEAD"])?;
    let mut head: BTreeMap<String, (u32, String)> = BTreeMap::new();
    for record in head_listing.split(|byte| *byte == 0) {
        if record.is_empty() {
            continue;
        }
        let text = String::from_utf8_lossy(record);
        let Some((meta, path)) = text.split_once('\t') else {
            continue;
        };
        let mut fields = meta.split_whitespace();
        let Some(mode) = fields.next() else { continue };
        let Some(kind) = fields.next() else { continue };
        let Some(oid) = fields.next() else { continue };
        if kind != "blob" {
            continue;
        }
        let mode = u32::from_str_radix(mode, 8).unwrap_or(0o100644);
        head.insert(path.to_string(), (mode, oid.to_string()));
    }

    let index_listing = git_bytes(root, &["ls-files", "--stage", "-z"])?;
    let mut index: BTreeMap<String, (u32, String)> = BTreeMap::new();
    for record in index_listing.split(|byte| *byte == 0) {
        if record.is_empty() {
            continue;
        }
        let text = String::from_utf8_lossy(record);
        let Some((meta, path)) = text.split_once('\t') else {
            continue;
        };
        let mut fields = meta.split_whitespace();
        let Some(mode) = fields.next() else { continue };
        let Some(oid) = fields.next() else { continue };
        let Some(stage) = fields.next() else { continue };
        // Merge-conflict stages have no single index entry to reproduce; leave
        // them untouched rather than inventing a resolution.
        if stage != "0" {
            continue;
        }
        let mode = u32::from_str_radix(mode, 8).unwrap_or(0o100644);
        index.insert(path.to_string(), (mode, oid.to_string()));
    }

    let mut entries = BTreeMap::new();
    for (path, (mode, oid)) in &index {
        if head.get(path) == Some(&(*mode, oid.clone())) {
            continue;
        }
        let _ = validate_relative(path)?;
        if secret_match(secret, path) || build.is_match(path) {
            continue;
        }
        let bytes = git_bytes(root, &["cat-file", "blob", oid])?;
        let content_id = ContentId::from_bytes(&bytes).to_string();
        let vpath = format!("backups/{target_slug}/index/{path}");
        vfs.put(&vpath, &bytes, "application/octet-stream", Expect::Any)?;
        stats.bytes_read += bytes.len() as u64;
        stats.bytes_written += bytes.len() as u64;
        stats.stored_files += 1;
        entries.insert(
            path.clone(),
            IndexEntry {
                mode: *mode,
                oid: oid.clone(),
                content_id,
                size: bytes.len() as u64,
            },
        );
    }
    let deleted: Vec<String> = head
        .keys()
        .filter(|path| !index.contains_key(*path))
        .cloned()
        .collect();
    Ok((entries, deleted))
}

/// Back up one dirty worktree incrementally.
#[allow(clippy::too_many_arguments)]
pub fn backup(
    target: &Target,
    vfs_root: &Path,
    cas: Option<&Path>,
    authorized_roots: &[PathBuf],
    allow_nodes: &[String],
    owner: &str,
    extra_excludes: &[String],
    carry_bundle: bool,
) -> Result<BackupReport> {
    let root = canonical(&target.path)?;
    if !under(&root, authorized_roots) {
        bail!("{} is outside the authorized backup roots", root.display());
    }
    let state = worktree_state(target)?;
    let mut vfs = Vfs::open_with(vfs_root, NodeRole::Full, cas)?;
    let previous = latest_manifest(&mut vfs, &target.name)?;
    let previous_files = previous
        .as_ref()
        .map(|manifest| manifest.files.clone())
        .unwrap_or_default();
    let secret = secret_set(extra_excludes)?;
    let build = build_set()?;
    let entries = status_entries(&root)?;
    let mut files = BTreeMap::new();
    let mut excluded = Vec::new();
    let mut stats = Stats {
        tracked_candidates: entries.len(),
        ..Stats::default()
    };
    for (rel, x, y) in entries {
        let _ = validate_relative(&rel)?;
        if secret_match(&secret, &rel) {
            excluded.push(ExcludedPath {
                path: rel,
                reason: "secret_or_acl_glob".to_string(),
            });
            stats.excluded_files += 1;
            continue;
        }
        if build.is_match(&rel) {
            excluded.push(ExcludedPath {
                path: rel,
                reason: "build_or_cache_glob".to_string(),
            });
            stats.excluded_files += 1;
            continue;
        }
        if rel.split('/').any(|part| part == ".git") {
            excluded.push(ExcludedPath {
                path: rel,
                reason: "git_internal".to_string(),
            });
            stats.excluded_files += 1;
            continue;
        }
        let absolute = root.join(&rel);
        let meta = match fs::symlink_metadata(&absolute) {
            Ok(meta) => meta,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                files.insert(
                    rel,
                    FileRecord {
                        content_id: None,
                        size: 0,
                        mode: 0o644,
                        index_status: x.to_string(),
                        worktree_status: y.to_string(),
                        staged: x != ' ' && x != '?',
                        untracked: x == '?' && y == '?',
                        deleted: true,
                    },
                );
                continue;
            }
            Err(error) => {
                return Err(error).with_context(|| format!("stat {}", absolute.display()));
            }
        };
        if meta.file_type().is_symlink() || meta.is_dir() {
            excluded.push(ExcludedPath {
                path: rel,
                reason: "not_regular_file".to_string(),
            });
            stats.excluded_files += 1;
            continue;
        }
        let bytes = fs::read(&absolute).with_context(|| format!("read {}", absolute.display()))?;
        stats.bytes_read += bytes.len() as u64;
        let content_id = ContentId::from_bytes(&bytes).to_string();
        let mode = if meta.permissions().mode() & 0o111 != 0 {
            0o755
        } else {
            0o644
        };
        files.insert(
            rel,
            FileRecord {
                content_id: Some(content_id),
                size: bytes.len() as u64,
                mode,
                index_status: x.to_string(),
                worktree_status: y.to_string(),
                staged: x != ' ' && x != '?',
                untracked: x == '?' && y == '?',
                deleted: false,
            },
        );
    }

    // Store only new content. VFS itself deduplicates, but this count is the
    // honest incremental measure and keeps a repeat run from writing versions.
    for (rel, file) in &files {
        let Some(content_id) = &file.content_id else {
            continue;
        };
        if previous_files
            .get(rel)
            .and_then(|old| old.content_id.as_ref())
            == Some(content_id)
        {
            stats.reused_files += 1;
            continue;
        }
        let bytes = fs::read(root.join(rel))?;
        let vpath = format!("backups/{}/files/{}", slug(&target.name), rel);
        vfs.put(&vpath, &bytes, "application/octet-stream", Expect::Any)?;
        stats.stored_files += 1;
        stats.bytes_written += bytes.len() as u64;
    }

    let target_slug = slug(&target.name);
    let (index, index_deleted) =
        index_snapshot(&root, &mut vfs, &target_slug, &secret, &build, &mut stats)?;

    let mut bundle = None;
    let mut bundle_error = None;
    if carry_bundle {
        let seq = BUNDLE_SEQ.fetch_add(1, Ordering::Relaxed);
        let tmp = std::env::temp_dir().join(format!(
            "worktree-backup-{}-{}-{}.bundle",
            std::process::id(),
            now_ms(),
            seq
        ));
        let mut bundled_refs = None;
        let run = |args: &[&str]| -> Result<()> {
            let result = Command::new("git")
                .arg("-C")
                .arg(&root)
                .args(["bundle", "create"])
                .arg(&tmp)
                .args(args)
                .output()
                .with_context(|| format!("create bundle in {}", root.display()))?;
            if result.status.success() {
                Ok(())
            } else {
                bail!("{}", String::from_utf8_lossy(&result.stderr))
            }
        };
        if run(&["--all"]).is_ok() {
            bundled_refs = Some(state.refs.clone());
        } else {
            let branch_ref = state
                .branch
                .as_ref()
                .map(|branch| format!("refs/heads/{branch}"));
            let mut fallback = Vec::new();
            if let Some(reference) = &branch_ref {
                fallback.push(reference.as_str());
            }
            if run(&fallback).is_ok() {
                let mut refs = BTreeMap::new();
                if let (Some(reference), Some(head)) = (branch_ref, state.head.clone()) {
                    refs.insert(reference, head);
                } else if let Some(head) = state.head.clone() {
                    refs.insert("HEAD".to_string(), head);
                }
                bundled_refs = Some(refs);
            } else {
                // HEAD alone is still useful for a shallow checkout whose other
                // refs predate the shallow boundary.
                if run(&["HEAD"]).is_ok() {
                    let mut refs = BTreeMap::new();
                    if let Some(head) = state.head.clone() {
                        refs.insert("HEAD".to_string(), head);
                    }
                    bundled_refs = Some(refs);
                }
            }
        }
        if let Some(refs) = bundled_refs {
            let bytes = fs::read(&tmp).with_context(|| format!("read {}", tmp.display()))?;
            let content_id = ContentId::from_bytes(&bytes).to_string();
            let vpath = format!("backups/{}/repo.bundle", slug(&target.name));
            let existing = vfs.file(&vpath)?;
            let write = !existing
                .as_ref()
                .is_some_and(|entry| entry.content_id.to_string() == content_id);
            if write {
                vfs.put(&vpath, &bytes, "application/x-git-bundle", Expect::Any)?;
                stats.bytes_written += bytes.len() as u64;
            }
            bundle = Some(GitBundle {
                content_id,
                size: bytes.len() as u64,
                partial: refs.len() < state.refs.len(),
                refs,
            });
        } else {
            let _ = fs::remove_file(&tmp);
            bundle_error = Some("git bundle could not traverse the shallow repository; dirty files and ref map preserved, but ref objects are not carried".to_string());
        }
    }

    let backup_id = format!("{}-{}", state.head.as_deref().unwrap_or("noh"), now_ms());
    let excluded_patterns_digest = patterns_digest(extra_excludes);
    let manifest = Manifest {
        schema: MANIFEST_SCHEMA.to_string(),
        backup_id: backup_id.clone(),
        created_at_ms: now_ms(),
        target: Target {
            name: target.name.clone(),
            path: root.clone(),
            repo: state.repo.clone(),
        },
        acl: Acl {
            owner: owner.to_string(),
            allow_nodes: allow_nodes.to_vec(),
        },
        git: state.clone(),
        previous: previous.as_ref().map(|manifest| manifest.backup_id.clone()),
        files,
        index,
        index_deleted,
        index_version: 1,
        excluded: excluded.clone(),
        excluded_patterns_digest,
        replicas: Vec::new(),
        bundle,
        bundle_error,
        stats: stats.clone(),
    };
    let (_, manifest_bytes) = put_manifest(&mut vfs, &manifest)?;
    stats.bytes_written += manifest_bytes;
    Ok(BackupReport {
        schema: BACKUP_SCHEMA.to_string(),
        target: target.name.clone(),
        backup_id,
        manifest_path: format!("backups/{}/latest.json", slug(&target.name)),
        previous_backup: manifest.previous.clone(),
        stats,
        dirty: DirtyCounts {
            staged: state.staged,
            unstaged: state.unstaged,
            untracked: state.untracked,
            conflicts: state.conflicts,
        },
        excluded: excluded.len(),
        bundle: manifest.bundle.is_some(),
        bundle_error: manifest.bundle_error.clone(),
    })
}

/// Restore a manifest into an empty or existing directory on an authorized node.
#[allow(clippy::too_many_arguments)]
pub fn restore(
    target_name: &str,
    backup_id: Option<&str>,
    vfs_root: &Path,
    cas: Option<&Path>,
    destination: &Path,
    authorized_roots: &[PathBuf],
    node: &str,
    apply_index: bool,
) -> Result<RestoreReport> {
    let dest = canonical_allow_missing(destination)?;
    if !under(&dest, authorized_roots) {
        bail!("{} is outside the authorized restore roots", dest.display());
    }
    let mut vfs = Vfs::open_with(vfs_root, NodeRole::Full, cas)?;
    let manifest_path = match backup_id {
        Some(id) => format!("backups/{}/{}/manifest.json", slug(target_name), id),
        None => format!("backups/{}/latest.json", slug(target_name)),
    };
    let bytes = vfs
        .get(&manifest_path)
        .with_context(|| format!("read {manifest_path}"))?;
    let manifest: Manifest = serde_json::from_slice(&bytes)?;
    if !manifest.acl.allow_nodes.is_empty()
        && !manifest
            .acl
            .allow_nodes
            .iter()
            .any(|allowed| allowed == node)
    {
        bail!(
            "node {node} is not in the backup ACL for {}",
            manifest.target.name
        );
    }
    fs::create_dir_all(&dest)?;
    let mut bundle_written = false;
    let mut restored_refs = BTreeMap::new();
    let mut base_materialized = false;
    let mut checkout_error = None;
    if manifest.bundle.is_some() {
        let bundle_path = dest.join(".worktree-backup-repo.bundle");
        let bundle_bytes = vfs.get(&format!("backups/{}/repo.bundle", slug(target_name)))?;
        fs::write(&bundle_path, &bundle_bytes)?;
        if git(&dest, &["rev-parse", "--git-dir"]).is_err() {
            git(&dest, &["init", "-q"])?;
        }
        let _ = git(
            &dest,
            &[
                "fetch",
                "--update-head-ok",
                bundle_path.to_string_lossy().as_ref(),
                "refs/heads/*:refs/heads/*",
                "refs/tags/*:refs/tags/*",
            ],
        );
        let refs_to_restore = manifest
            .bundle
            .as_ref()
            .map(|bundle| &bundle.refs)
            .unwrap_or(&manifest.git.refs);
        for (name, sha) in refs_to_restore {
            if name != "HEAD" && git(&dest, &["update-ref", name, sha]).is_ok() {
                restored_refs.insert(name.clone(), sha.clone());
            }
        }
        // The bundle carries refs and objects, not a working tree. Check out the
        // recorded head so clean base files exist; the dirty overlay is written
        // below and the index is restored afterwards.
        let mut candidates = Vec::new();
        if let Some(head) = manifest.git.head.clone() {
            candidates.push(head);
        }
        if let Some(bundle) = manifest.bundle.as_ref() {
            for head in bundle.refs.values() {
                if !candidates.contains(head) {
                    candidates.push(head.clone());
                }
            }
        }
        for head in candidates {
            match git(&dest, &["checkout", "--quiet", "--force", &head]) {
                Ok(_) => {
                    base_materialized = true;
                    checkout_error = None;
                    break;
                }
                Err(error) => checkout_error = Some(error.to_string()),
            }
        }
        let _ = fs::remove_file(&bundle_path);
        bundle_written = true;
    }
    let mut index_applied = 0usize;
    let mut index_removed = 0usize;
    if apply_index && bundle_written && manifest.index_version >= 1 {
        for rel in &manifest.index_deleted {
            let _ = validate_relative(rel)?;
            git(&dest, &["update-index", "--force-remove", rel])
                .with_context(|| format!("stage deletion of {rel} in {}", dest.display()))?;
            index_removed += 1;
        }
        for (rel, entry) in &manifest.index {
            let _ = validate_relative(rel)?;
            let bytes = vfs.get(&format!("backups/{}/index/{}", slug(target_name), rel))?;
            let oid = hash_object_stdin(&dest, &bytes)?;
            if oid != entry.oid {
                bail!(
                    "stored index blob for {rel} hashed to {oid}, expected {}",
                    entry.oid
                );
            }
            let cacheinfo = format!("{:o},{},{}", entry.mode, oid, rel);
            git(&dest, &["update-index", "--add", "--cacheinfo", &cacheinfo])
                .with_context(|| format!("restore index entry for {rel}"))?;
            index_applied += 1;
        }
    }
    let mut written = 0usize;
    let mut removed = 0usize;
    let mut staged = index_applied;
    for (rel, record) in &manifest.files {
        let relative = validate_relative(rel)?;
        let target = dest.join(&relative);
        if record.deleted {
            match fs::remove_file(&target) {
                Ok(()) => removed += 1,
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
                Err(error) => {
                    return Err(error).with_context(|| format!("remove {}", target.display()));
                }
            }
            continue;
        }
        let Some(_content_id) = &record.content_id else {
            continue;
        };
        let bytes = vfs.get(&format!("backups/{}/files/{}", slug(target_name), rel))?;
        if let Some(parent) = target.parent() {
            fs::create_dir_all(parent)?;
        }
        fs::write(&target, bytes)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&target, fs::Permissions::from_mode(record.mode))?;
        }
        written += 1;
        if manifest.index_version == 0 && apply_index && record.staged && bundle_written {
            let status = Command::new("git")
                .arg("-C")
                .arg(&dest)
                .args(["add", "--"])
                .arg(&relative)
                .status()?;
            if status.success() {
                staged += 1;
            }
        }
    }
    Ok(RestoreReport {
        schema: "fpl.worktree-restore/v1".to_string(),
        target: target_name.to_string(),
        backup_id: manifest.backup_id,
        destination: dest,
        node: node.to_string(),
        files_written: written,
        files_removed: removed,
        refs: restored_refs,
        staged,
        index_applied,
        index_removed,
        bundle: bundle_written,
        base_materialized,
        checkout_error,
    })
}

fn project_id(state: &WorktreeState) -> String {
    let Some(remote) = state.remote.as_deref() else {
        return format!("path:{}", state.path.display());
    };
    let remote = remote.trim().trim_end_matches(".git");
    if !remote.contains("://")
        && let Some((_, path)) = remote.split_once(':')
    {
        return path.trim_start_matches('/').to_string();
    }
    if let Some((_, rest)) = remote.split_once("://")
        && let Some((_, path)) = rest.split_once('/')
    {
        return path.trim_start_matches('/').to_string();
    }
    format!("path:{}", state.path.display())
}

fn role_for(state: &WorktreeState) -> String {
    if let Some(repo) = &state.repo
        && let Ok(listing) = git(repo, &["worktree", "list", "--porcelain"])
        && let Some(first) = listing
            .lines()
            .find_map(|line| line.strip_prefix("worktree "))
        && canonical(Path::new(first)).ok() == canonical(&state.path).ok()
    {
        return "primary".to_string();
    }
    "worktree".to_string()
}

fn patterns_digest(extra: &[String]) -> String {
    let mut hasher = blake3::Hasher::new();
    for pattern in SECRET_GLOBS
        .iter()
        .copied()
        .chain(extra.iter().map(String::as_str))
    {
        hasher.update(pattern.as_bytes());
        hasher.update(b"\n");
    }
    hasher.finalize().to_hex().to_string()
}

fn bounded_message(alert: &Alert) -> String {
    let mut text = format!(
        "{} {}: {} (head {}, branch {}, lag {} ms)",
        alert.target,
        alert.state,
        if alert.reasons.is_empty() {
            "current".to_string()
        } else {
            alert.reasons.join(",")
        },
        alert.head.as_deref().unwrap_or("none"),
        alert.branch.as_deref().unwrap_or("detached"),
        alert.lag_ms.unwrap_or(0)
    );
    text.truncate(512);
    text
}

/// Compute an alert from the current worktree and the latest backup.
pub fn alert_for(
    target: &Target,
    vfs_root: &Path,
    cas: Option<&Path>,
    node: &str,
    stale_after_ms: u64,
) -> Result<Alert> {
    alert_for_context(
        target,
        vfs_root,
        cas,
        node,
        stale_after_ms,
        &AlertContext {
            desktop: "fpl",
            ..AlertContext::default()
        },
    )
}

/// Alert with the projection identity explicitly named.
pub fn alert_for_context(
    target: &Target,
    vfs_root: &Path,
    cas: Option<&Path>,
    node: &str,
    stale_after_ms: u64,
    ctx: &AlertContext<'_>,
) -> Result<Alert> {
    let state = worktree_state(target)?;
    let mut vfs = Vfs::open_with(vfs_root, NodeRole::Full, cas)?;
    let latest = latest_manifest(&mut vfs, &target.name)?;
    let dirty = DirtyCounts {
        staged: state.staged,
        unstaged: state.unstaged,
        untracked: state.untracked,
        conflicts: state.conflicts,
    };
    let mut reasons = Vec::new();
    if dirty.dirty() {
        reasons.push("dirty".to_string());
    }
    let (last_backup, backup_at, age) = match latest.as_ref() {
        Some(manifest) => (
            Some(manifest.backup_id.clone()),
            Some(manifest.created_at_ms),
            Some(now_ms().saturating_sub(manifest.created_at_ms)),
        ),
        None => (None, None, None),
    };
    let unreplicated = age.is_none_or(|age| age > stale_after_ms);
    if unreplicated {
        reasons.push("unreplicated".to_string());
    }
    let stale = latest.as_ref().is_some_and(|manifest| {
        manifest.git.head != state.head
            || manifest.git.branch != state.branch
            || manifest.git.refs != state.refs
    });
    if stale {
        reasons.push("stale".to_string());
    }
    let (excluded_count, excluded_reasons, digest, preserve) = latest
        .as_ref()
        .map(|manifest| {
            let mut reasons: Vec<String> = manifest
                .excluded
                .iter()
                .map(|entry| entry.reason.clone())
                .collect::<BTreeSet<_>>()
                .into_iter()
                .collect();
            reasons.sort();
            let preserve = Preserve {
                staged: manifest.files.values().filter(|file| file.staged).count(),
                untracked: manifest
                    .files
                    .values()
                    .filter(|file| file.untracked)
                    .count(),
                refs: manifest.git.refs.clone(),
            };
            (
                manifest.excluded.len(),
                reasons,
                if manifest.excluded_patterns_digest.is_empty() {
                    patterns_digest(&[])
                } else {
                    manifest.excluded_patterns_digest.clone()
                },
                preserve,
            )
        })
        .unwrap_or_else(|| (0, Vec::new(), patterns_digest(&[]), Preserve::default()));
    let emitted = now_ms();
    let event_kind = reasons
        .first()
        .cloned()
        .unwrap_or_else(|| "current".to_string());
    let dedupe = blake3::hash(
        format!(
            "{}|{}|{}|{}|{}",
            node,
            ctx.desktop,
            target.name,
            state.path.display(),
            reasons.join(",")
        )
        .as_bytes(),
    )
    .to_hex()
    .to_string();
    let bundle = latest
        .as_ref()
        .and_then(|manifest| manifest.bundle.as_ref());
    let bundle_error = latest
        .as_ref()
        .and_then(|manifest| manifest.bundle_error.clone());
    let bundle_partial = bundle.is_some_and(|bundle| bundle.partial);
    let backup_complete = bundle.is_some() && !bundle_partial && bundle_error.is_none();
    let acl_scope = latest
        .as_ref()
        .map(|manifest| {
            format!(
                "owner={};allow_nodes={}",
                manifest.acl.owner,
                manifest.acl.allow_nodes.join(",")
            )
        })
        .unwrap_or_else(|| "owner=unknown;allow_nodes=".to_string());
    let project = ctx
        .project
        .map(str::to_string)
        .unwrap_or_else(|| project_id(&state));
    let severity = if reasons.is_empty() {
        "info"
    } else {
        "warning"
    };
    let role = ctx
        .role
        .map(str::to_string)
        .unwrap_or_else(|| role_for(&state));
    let mut alert = Alert {
        schema: ALERT_SCHEMA.to_string(),
        target: target.name.clone(),
        node: node.to_string(),
        state: if reasons.is_empty() {
            "current".to_string()
        } else {
            reasons.join(",")
        },
        reasons,
        dirty,
        head: state.head,
        branch: state.branch,
        last_backup,
        backup_age_ms: age,
        unreplicated,
        stale,
        emitted_at_ms: emitted,
        desktop: ctx.desktop.to_string(),
        project,
        path: state.path.clone(),
        role,
        worktree_id: ctx.worktree_id.map(str::to_string),
        backup_id: backup_complete
            .then(|| latest.as_ref().map(|manifest| manifest.backup_id.clone()))
            .flatten(),
        backup_complete,
        bundle_partial,
        bundle_error,
        manifest_path: latest
            .as_ref()
            .map(|_| format!("backups/{}/latest.json", slug(&target.name))),
        last_backup_at_ms: backup_at,
        last_replicated_at_ms: None,
        lag_ms: age,
        replicas: ctx.replicas.to_vec(),
        acl_scope,
        excluded_count,
        excluded_reasons,
        excluded_patterns_digest: digest,
        preserve,
        event_id: format!("{}-{}", dedupe, emitted),
        dedupe_key: dedupe,
        severity: severity.to_string(),
        kind: event_kind,
        first_seen_ms: emitted,
        last_seen_ms: emitted,
        message: String::new(),
    };
    alert.message = bounded_message(&alert);
    Ok(alert)
}

/// Write an alert into the existing Records book and optionally publish it.
pub fn emit_alert(
    alert: &Alert,
    records_root: &Path,
    book: &str,
    unibus_config: Option<&Path>,
) -> Result<Option<String>> {
    let mut host = RecordsBookHost::open(records_root, book, ALERT_COLLECTION)?;
    let body = serde_json::to_vec(alert)?;
    let entry = records::Entry {
        key: records::Key {
            collection: ALERT_COLLECTION.to_string(),
            id: format!("worktree/{}", slug(&alert.target)),
        },
        schema: ALERT_SCHEMA.to_string(),
        revision: 0,
        updated_at_ms: 0,
        origin: String::new(),
        deleted: false,
        body,
    };
    <RecordsBookHost as records::Host>::upsert(&mut host, entry)
        .map_err(|error| anyhow!("write alert record: {error:?}"))?;
    if let Some(config_path) = unibus_config {
        let bytes =
            fs::read(config_path).with_context(|| format!("read {}", config_path.display()))?;
        let mut config: unibus::client::ClientConfig = serde_json::from_slice(&bytes)?;
        config.resolve_token_file(config_path);
        let session = unibus_sdk::Session::connect(config).context("connect unibus")?;
        let id = session.publish(unibus_sdk::Publish {
            destination: None,
            kind: ALERT_KIND.to_string(),
            body: serde_json::to_value(alert)?,
        })?;
        return Ok(Some(id));
    }
    Ok(None)
}

/// Read the inventory's latest backup state without modifying anything.
pub fn backup_index(vfs_root: &Path, cas: Option<&Path>) -> Result<BTreeMap<String, BackupIndex>> {
    let vfs = Vfs::open_with(vfs_root, NodeRole::Full, cas)?;
    let mut out = BTreeMap::new();
    for entry in vfs.list("backups")? {
        let parts: Vec<&str> = entry.path.split('/').collect();
        if parts.len() >= 2 {
            let index = out
                .entry(parts[1].to_string())
                .or_insert_with(BackupIndex::default);
            index.backups += 1;
            if parts.last() == Some(&"manifest.json") {
                index.latest_manifest = Some(entry.path.clone());
            }
        }
    }
    Ok(out)
}

/// Return the manifest for a backup without restoring it.
pub fn read_manifest(
    target: &str,
    backup_id: Option<&str>,
    vfs_root: &Path,
    cas: Option<&Path>,
) -> Result<Manifest> {
    let mut vfs = Vfs::open_with(vfs_root, NodeRole::Full, cas)?;
    let path = match backup_id {
        Some(id) => format!("backups/{}/{}/manifest.json", slug(target), id),
        None => format!("backups/{}/latest.json", slug(target)),
    };
    Ok(serde_json::from_slice(&vfs.get(&path)?)?)
}

/// The VFS `FileEntry` is public for callers wiring a Canvas projection.
pub fn backup_entries(vfs_root: &Path, cas: Option<&Path>, prefix: &str) -> Result<Vec<FileEntry>> {
    let vfs = Vfs::open_with(vfs_root, NodeRole::Full, cas)?;
    Ok(vfs.list(prefix)?)
}

// `unix` is a target family, not a cfg feature; keep the import out of the
// top-level surface so a non-unix build still compiles the rest.
#[cfg(unix)]
use std::os::unix::fs::PermissionsExt;
