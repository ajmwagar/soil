use std::collections::BTreeMap;

use crate::error::ImportBlocked;
use crate::hub::normalize_license;
use crate::types::{
    DatasetPlan, ImportAction, ImportPlan, IndexTarget, ParquetFile, Quota, RepoMetadata, RepoRef,
    ResumePlan, Verification,
};

fn check_access(metadata: &RepoMetadata, quota: &Quota) -> Result<String, ImportBlocked> {
    if metadata.private && !quota.allow_private {
        return Err(ImportBlocked::Private);
    }
    if metadata.gated && !quota.allow_gated {
        return Err(ImportBlocked::Gated);
    }
    let license = metadata
        .license
        .as_deref()
        .map(normalize_license)
        .unwrap_or_else(|| "unknown".to_string());
    if license == "unknown" {
        if quota.allow_missing_license {
            return Ok(license);
        }
        return Err(ImportBlocked::LicenseMissing);
    }
    if !quota
        .allowed_licenses
        .iter()
        .map(|allowed| normalize_license(allowed))
        .any(|allowed| allowed == license)
    {
        return Err(ImportBlocked::LicenseNotAllowed(license));
    }
    Ok(license)
}

fn source_url(metadata: &RepoMetadata, path: &str) -> String {
    format!(
        "https://huggingface.co/{}{}/resolve/{}/{}",
        metadata.repo.kind.url_prefix(),
        metadata.repo.id,
        metadata.repo.revision,
        path
    )
}

/// Build a dry-run, content-addressed import plan. It never fetches bytes.
pub fn plan_import(
    metadata: &RepoMetadata,
    vfs_prefix: &str,
    quota: &Quota,
) -> Result<ImportPlan, ImportBlocked> {
    let _license = check_access(metadata, quota)?;
    let source_files =
        u32::try_from(metadata.files.len()).map_err(|_| ImportBlocked::QuotaFiles {
            needed: u32::MAX,
            limit: quota.max_files,
        })?;
    let mut source_bytes = 0u64;
    let mut actions: Vec<ImportAction> = Vec::new();
    let mut by_key: BTreeMap<String, usize> = BTreeMap::new();

    for file in &metadata.files {
        if file.blob_id.is_empty() && file.lfs_sha256.is_none() && file.xet_hash.is_none() {
            return Err(ImportBlocked::Unverifiable(file.path.clone()));
        }
        source_bytes = source_bytes.saturating_add(file.size);
        let content_key = file.content_key();
        if let Some(index) = by_key.get(&content_key) {
            actions[*index].aliases.push(file.path.clone());
            continue;
        }
        let action = ImportAction {
            path: file.path.clone(),
            vfs_path: format!("{}/{}", vfs_prefix.trim_end_matches('/'), content_key),
            size: file.size,
            source_url: source_url(metadata, &file.path),
            content_key: content_key.clone(),
            verification: file.verification(),
            expected_sha256: file.lfs_sha256.clone(),
            expected_git_blob_id: if file.blob_id.is_empty() {
                None
            } else {
                Some(file.blob_id.clone())
            },
            xet_hash: file.xet_hash.clone(),
            resume: ResumePlan::default(),
            aliases: Vec::new(),
        };
        by_key.insert(content_key, actions.len());
        actions.push(action);
    }

    let unique_files = u32::try_from(actions.len()).map_err(|_| ImportBlocked::QuotaFiles {
        needed: u32::MAX,
        limit: quota.max_files,
    })?;
    if unique_files > quota.max_files {
        return Err(ImportBlocked::QuotaFiles {
            needed: unique_files,
            limit: quota.max_files,
        });
    }
    let total_bytes = actions
        .iter()
        .fold(0u64, |total, action| total.saturating_add(action.size));
    if total_bytes > quota.max_bytes {
        return Err(ImportBlocked::QuotaBytes {
            needed: total_bytes,
            limit: quota.max_bytes,
        });
    }
    let unverified: Vec<String> = actions
        .iter()
        .filter(|action| action.verification != Verification::LfsSha256)
        .map(|action| action.path.clone())
        .collect();
    Ok(ImportPlan {
        repo: metadata.repo.clone(),
        dry_run: true,
        source_files,
        unique_files,
        source_bytes,
        total_bytes,
        deduped_bytes: source_bytes.saturating_sub(total_bytes),
        verified: unverified.is_empty(),
        unverified,
        actions,
    })
}

/// Parquet dataset plan. Lists bounded Parquet files and the existing
/// `soil:index` target; it does not claim row streaming until the Arrow/Parquet
/// reader is wired into that host.
pub fn dataset_plan(metadata: &RepoMetadata, quota: &Quota) -> Result<DatasetPlan, ImportBlocked> {
    let _license = check_access(metadata, quota)?;
    let parquet_files: Vec<ParquetFile> = metadata
        .files
        .iter()
        .filter(|file| file.path.ends_with(".parquet"))
        .map(|file| ParquetFile {
            path: file.path.clone(),
            size: file.size,
            lfs_sha256: file.lfs_sha256.clone(),
            xet_hash: file.xet_hash.clone(),
            source_url: source_url(metadata, &file.path),
        })
        .collect();
    let total_bytes = parquet_files
        .iter()
        .fold(0u64, |total, file| total.saturating_add(file.size));
    if total_bytes > quota.max_bytes {
        return Err(ImportBlocked::QuotaBytes {
            needed: total_bytes,
            limit: quota.max_bytes,
        });
    }
    let repo: RepoRef = metadata.repo.clone();
    Ok(DatasetPlan {
        repo: repo.clone(),
        dry_run: true,
        parquet_files,
        total_bytes,
        index_target: IndexTarget {
            book: "soil-index".into(),
            collection: format!("dataset/{}@{}", repo.id, repo.revision),
            query_layer: "soil:index".into(),
        },
        batch_rows: 1024,
        row_streaming: false,
        blocker: Some(
            "Arrow/Parquet row reader is not wired into the existing soil:index host; this is a bounded metadata plan only"
                .into(),
        ),
    })
}
