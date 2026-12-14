use std::{
    fs,
    path::{Path, PathBuf},
    thread,
    time::Duration,
};

use anyhow::{Result, bail};
use clap::{Parser, Subcommand};
use serde::Serialize;
use soil_worktree_backup::{
    Alert, AlertContext, BackupReport, InventoryReport, Manifest, RestoreReport, Target,
    alert_for_context, backup, emit_alert, inventory, read_manifest, restore,
};

#[derive(Parser, Debug)]
#[command(
    name = "soil-worktree-backup",
    about = "Incremental dirty-worktree backups and alerts over existing VFS/Records/Unibus stores"
)]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand, Debug)]
enum Command {
    /// Enumerate worktrees, VFS backup indexes, and GitMyc refs.
    Inventory {
        #[arg(long = "target", value_name = "PATH")]
        targets: Vec<PathBuf>,
        #[arg(long)]
        vfs_root: PathBuf,
        #[arg(long)]
        cas: Option<PathBuf>,
        #[arg(long)]
        gitmyc_refs: Option<PathBuf>,
        #[arg(long, default_value = "agora-one")]
        node: String,
        #[arg(long)]
        out: Option<PathBuf>,
    },
    /// Record dirty/staged/untracked files and refs into the existing VFS.
    Backup {
        #[arg(long)]
        target: PathBuf,
        #[arg(long)]
        name: Option<String>,
        #[arg(long)]
        vfs_root: PathBuf,
        #[arg(long)]
        cas: Option<PathBuf>,
        #[arg(long = "authorized-root", value_name = "PATH")]
        authorized_roots: Vec<PathBuf>,
        #[arg(long = "allow-node")]
        allow_nodes: Vec<String>,
        #[arg(long, default_value = "worktree-backup")]
        owner: String,
        #[arg(long = "exclude")]
        excludes: Vec<String>,
        #[arg(long)]
        no_bundle: bool,
        #[arg(long)]
        out: Option<PathBuf>,
    },
    /// Restore a backup into an authorized destination.
    Restore {
        #[arg(long)]
        target: String,
        #[arg(long)]
        backup: Option<String>,
        #[arg(long)]
        vfs_root: PathBuf,
        #[arg(long)]
        cas: Option<PathBuf>,
        #[arg(long)]
        destination: PathBuf,
        #[arg(long = "authorized-root", value_name = "PATH")]
        authorized_roots: Vec<PathBuf>,
        #[arg(long, default_value = "agora-one")]
        node: String,
        #[arg(long)]
        apply_index: bool,
        #[arg(long)]
        out: Option<PathBuf>,
    },
    /// Write a dirty/unreplicated/stale alert to Records and optional Unibus.
    Alert {
        #[arg(long)]
        target: PathBuf,
        #[arg(long)]
        name: Option<String>,
        #[arg(long)]
        vfs_root: PathBuf,
        #[arg(long)]
        cas: Option<PathBuf>,
        #[arg(long)]
        records_root: PathBuf,
        #[arg(long, default_value = "worktree-backup")]
        book: String,
        #[arg(long)]
        unibus_config: Option<PathBuf>,
        #[arg(long, default_value = "agora-one")]
        node: String,
        #[arg(long, default_value = "fpl")]
        desktop: String,
        #[arg(long)]
        project: Option<String>,
        #[arg(long)]
        role: Option<String>,
        #[arg(long)]
        worktree_id: Option<String>,
        #[arg(long = "replica")]
        replicas: Vec<String>,
        #[arg(long, default_value_t = 24 * 60 * 60 * 1000)]
        stale_after_ms: u64,
        #[arg(long)]
        out: Option<PathBuf>,
    },
    /// Poll alerts and emit only when the state/reason set changes.
    Watch {
        #[arg(long)]
        target: PathBuf,
        #[arg(long)]
        name: Option<String>,
        #[arg(long)]
        vfs_root: PathBuf,
        #[arg(long)]
        cas: Option<PathBuf>,
        #[arg(long)]
        records_root: PathBuf,
        #[arg(long, default_value = "worktree-backup")]
        book: String,
        #[arg(long)]
        unibus_config: Option<PathBuf>,
        #[arg(long, default_value = "agora-one")]
        node: String,
        #[arg(long, default_value = "fpl")]
        desktop: String,
        #[arg(long)]
        project: Option<String>,
        #[arg(long)]
        role: Option<String>,
        #[arg(long)]
        worktree_id: Option<String>,
        #[arg(long = "replica")]
        replicas: Vec<String>,
        #[arg(long, default_value_t = 24 * 60 * 60 * 1000)]
        stale_after_ms: u64,
        #[arg(long, default_value_t = 30_000)]
        interval_ms: u64,
        #[arg(long)]
        once: bool,
    },
    /// Print a stored manifest without restoring it.
    Manifest {
        #[arg(long)]
        target: String,
        #[arg(long)]
        backup: Option<String>,
        #[arg(long)]
        vfs_root: PathBuf,
        #[arg(long)]
        cas: Option<PathBuf>,
        #[arg(long)]
        out: Option<PathBuf>,
    },
}

fn name_for(path: &Path, name: Option<String>) -> String {
    name.unwrap_or_else(|| {
        path.file_name()
            .map(|value| value.to_string_lossy().into_owned())
            .unwrap_or_else(|| "worktree".to_string())
    })
}

fn roots(values: &[PathBuf], target: &Path) -> Vec<PathBuf> {
    if !values.is_empty() {
        return values
            .iter()
            .filter_map(|path| fs::canonicalize(path).ok().or_else(|| Some(path.clone())))
            .collect();
    }
    let parent = fs::canonicalize(target)
        .ok()
        .and_then(|path| path.parent().map(PathBuf::from));
    parent.into_iter().collect()
}

fn write<T: Serialize>(value: &T, out: Option<&PathBuf>) -> Result<()> {
    let text = serde_json::to_string_pretty(value)?;
    if let Some(path) = out {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent)?;
        }
        fs::write(path, format!("{text}\n"))?;
    } else {
        println!("{text}");
    }
    Ok(())
}

fn main() -> Result<()> {
    let cli = Cli::parse();
    match cli.command {
        Command::Inventory {
            targets,
            vfs_root,
            cas,
            gitmyc_refs,
            node,
            out,
        } => {
            let targets: Vec<Target> = targets
                .into_iter()
                .map(|path| Target {
                    name: name_for(&path, None),
                    repo: Some(path.clone()),
                    path,
                })
                .collect();
            let report: InventoryReport = inventory(
                &targets,
                &vfs_root,
                cas.as_deref(),
                gitmyc_refs.as_deref(),
                &node,
            )?;
            write(&report, out.as_ref())
        }
        Command::Backup {
            target,
            name,
            vfs_root,
            cas,
            authorized_roots,
            allow_nodes,
            owner,
            excludes,
            no_bundle,
            out,
        } => {
            let name = name_for(&target, name);
            let target = Target {
                name: name.clone(),
                path: target.clone(),
                repo: Some(target),
            };
            let roots = roots(&authorized_roots, &target.path);
            if roots.is_empty() {
                bail!("--authorized-root is required");
            }
            let allow_nodes = if allow_nodes.is_empty() {
                vec![owner.clone()]
            } else {
                allow_nodes
            };
            let report: BackupReport = backup(
                &target,
                &vfs_root,
                cas.as_deref(),
                &roots,
                &allow_nodes,
                &owner,
                &excludes,
                !no_bundle,
            )?;
            write(&report, out.as_ref())
        }
        Command::Restore {
            target,
            backup,
            vfs_root,
            cas,
            destination,
            authorized_roots,
            node,
            apply_index,
            out,
        } => {
            let roots = roots(&authorized_roots, &destination);
            if roots.is_empty() {
                bail!("--authorized-root is required");
            }
            let report: RestoreReport = restore(
                &target,
                backup.as_deref(),
                &vfs_root,
                cas.as_deref(),
                &destination,
                &roots,
                &node,
                apply_index,
            )?;
            write(&report, out.as_ref())
        }
        Command::Alert {
            target,
            name,
            vfs_root,
            cas,
            records_root,
            book,
            unibus_config,
            node,
            desktop,
            project,
            role,
            worktree_id,
            replicas,
            stale_after_ms,
            out,
        } => {
            let name = name_for(&target, name);
            let target = Target {
                name,
                path: target.clone(),
                repo: Some(target),
            };
            let ctx = AlertContext {
                desktop: &desktop,
                project: project.as_deref(),
                role: role.as_deref(),
                worktree_id: worktree_id.as_deref(),
                replicas: &replicas,
            };
            let alert: Alert = alert_for_context(
                &target,
                &vfs_root,
                cas.as_deref(),
                &node,
                stale_after_ms,
                &ctx,
            )?;
            let request = emit_alert(&alert, &records_root, &book, unibus_config.as_deref())?;
            write(
                &serde_json::json!({"alert": alert, "unibus_request_id": request}),
                out.as_ref(),
            )
        }
        Command::Watch {
            target,
            name,
            vfs_root,
            cas,
            records_root,
            book,
            unibus_config,
            node,
            desktop,
            project,
            role,
            worktree_id,
            replicas,
            stale_after_ms,
            interval_ms,
            once,
        } => {
            let name = name_for(&target, name);
            let target = Target {
                name,
                path: target.clone(),
                repo: Some(target),
            };
            let ctx = AlertContext {
                desktop: &desktop,
                project: project.as_deref(),
                role: role.as_deref(),
                worktree_id: worktree_id.as_deref(),
                replicas: &replicas,
            };
            let mut previous: Option<String> = None;
            loop {
                let alert = alert_for_context(
                    &target,
                    &vfs_root,
                    cas.as_deref(),
                    &node,
                    stale_after_ms,
                    &ctx,
                )?;
                let fingerprint = format!("{}|{}", alert.state, alert.reasons.join(","));
                if previous.as_deref() != Some(&fingerprint) {
                    let request =
                        emit_alert(&alert, &records_root, &book, unibus_config.as_deref())?;
                    println!(
                        "{}",
                        serde_json::json!({"alert": alert, "unibus_request_id": request})
                    );
                    previous = Some(fingerprint);
                }
                if once {
                    break;
                }
                thread::sleep(Duration::from_millis(interval_ms));
            }
            Ok(())
        }
        Command::Manifest {
            target,
            backup,
            vfs_root,
            cas,
            out,
        } => {
            let manifest: Manifest =
                read_manifest(&target, backup.as_deref(), &vfs_root, cas.as_deref())?;
            write(&manifest, out.as_ref())
        }
    }
}
