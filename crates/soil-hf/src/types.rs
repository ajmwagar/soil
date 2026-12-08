use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RepoKind {
    Model,
    Dataset,
}

impl RepoKind {
    pub fn api_prefix(self) -> &'static str {
        match self {
            Self::Model => "models",
            Self::Dataset => "datasets",
        }
    }

    pub fn url_prefix(self) -> &'static str {
        match self {
            Self::Model => "",
            Self::Dataset => "datasets/",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct RepoRef {
    pub kind: RepoKind,
    pub id: String,
    /// The immutable Hub commit SHA, never `main`.
    pub revision: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Verification {
    /// HF LFS `sha256` content OID is available and is the CAS key.
    LfsSha256,
    /// Xet hash is present but no Xet verifier is wired; this is not a verified import.
    XetHashOnly,
    /// Non-LFS Git blob id; content SHA-256 must be computed after the bounded read.
    GitBlobId,
}

impl std::fmt::Display for Verification {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::LfsSha256 => formatter.write_str("lfs_sha256"),
            Self::XetHashOnly => formatter.write_str("xet_hash_only"),
            Self::GitBlobId => formatter.write_str("git_blob_id"),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct FileEntry {
    pub path: String,
    pub size: u64,
    pub blob_id: String,
    pub lfs_sha256: Option<String>,
    pub xet_hash: Option<String>,
}

impl FileEntry {
    pub fn content_key(&self) -> String {
        if let Some(lfs) = &self.lfs_sha256 {
            format!("sha256:{lfs}")
        } else if let Some(xet) = &self.xet_hash {
            format!("xet:{xet}")
        } else {
            format!("git:{}", self.blob_id)
        }
    }

    pub fn verification(&self) -> Verification {
        if self.lfs_sha256.is_some() {
            Verification::LfsSha256
        } else if self.xet_hash.is_some() {
            Verification::XetHashOnly
        } else {
            Verification::GitBlobId
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct RepoMetadata {
    pub repo: RepoRef,
    pub private: bool,
    pub gated: bool,
    pub license: Option<String>,
    pub tags: Vec<String>,
    pub files: Vec<FileEntry>,
}

/// Per-file cap for a metadata-only dry-run plan. A tokenizer/config above this
/// bound needs a separate approved import task, not a bigger implicit quota.
pub const METADATA_FILE_LIMIT: u64 = 1024 * 1024;

impl RepoMetadata {
    /// Metadata-only subset for a dry-run release check. Weights and dataset
    /// payloads never enter the plan without a separate approved import task.
    pub fn metadata_only(&self) -> Self {
        let mut selected = self.clone();
        selected.files.retain(|file| {
            file.size <= METADATA_FILE_LIMIT
                && (file.path.ends_with(".json")
                    || file.path.ends_with(".md")
                    || file.path.ends_with(".txt")
                    || file.path.ends_with(".gitattributes"))
        });
        selected
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Quota {
    pub max_bytes: u64,
    pub max_files: u32,
    pub allowed_licenses: Vec<String>,
    pub allow_gated: bool,
    pub allow_private: bool,
    /// Temporary fixture-only escape hatch. Default is false and must not be
    /// enabled for a production import.
    pub allow_missing_license: bool,
}

impl Quota {
    pub fn public_safe() -> Self {
        Self {
            max_bytes: 64 * 1024 * 1024,
            max_files: 64,
            allowed_licenses: vec![
                "apache-2.0".into(),
                "mit".into(),
                "bsd-3-clause".into(),
                "cc-by-4.0".into(),
                "other".into(),
            ],
            allow_gated: false,
            allow_private: false,
            allow_missing_license: false,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ResumePlan {
    pub chunk_size: u64,
    pub max_attempts: u32,
    pub supports_range: bool,
}

impl Default for ResumePlan {
    fn default() -> Self {
        Self {
            chunk_size: 8 * 1024 * 1024,
            max_attempts: 3,
            supports_range: true,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ImportAction {
    pub path: String,
    pub vfs_path: String,
    pub size: u64,
    pub source_url: String,
    pub content_key: String,
    pub verification: Verification,
    pub expected_sha256: Option<String>,
    pub expected_git_blob_id: Option<String>,
    pub xet_hash: Option<String>,
    pub resume: ResumePlan,
    /// Additional logical paths that resolve to the same content key.
    pub aliases: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ImportPlan {
    pub repo: RepoRef,
    pub dry_run: bool,
    pub source_files: u32,
    pub unique_files: u32,
    pub source_bytes: u64,
    pub total_bytes: u64,
    pub deduped_bytes: u64,
    /// True only when every action is LFS-SHA256 keyed.
    pub verified: bool,
    pub unverified: Vec<String>,
    pub actions: Vec<ImportAction>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct IndexTarget {
    /// Existing Soil index book; no new index service is created.
    pub book: String,
    pub collection: String,
    /// Existing query layer.
    pub query_layer: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ParquetFile {
    pub path: String,
    pub size: u64,
    pub lfs_sha256: Option<String>,
    pub xet_hash: Option<String>,
    pub source_url: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct DatasetPlan {
    pub repo: RepoRef,
    pub dry_run: bool,
    pub parquet_files: Vec<ParquetFile>,
    pub total_bytes: u64,
    pub index_target: IndexTarget,
    pub batch_rows: u32,
    /// False until the Arrow/Parquet reader is wired into the existing index host.
    pub row_streaming: bool,
    pub blocker: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct UmieProfile {
    pub model_id: String,
    pub revision: String,
    pub recipe: String,
    pub decoder_family: String,
    pub architecture: String,
    pub support_status: String,
    pub config_sha256: String,
    pub tensor_index_sha256: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ModelProjectRef {
    pub project_id: String,
    pub product_authority: String,
    pub manifest_path: String,
    pub manifest_sha256: String,
    pub confidentiality: String,
    pub release_state: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ReleaseDryRun {
    pub schema: String,
    pub live: bool,
    pub dry_run: bool,
    pub publication: String,
    pub founder_approval_required: bool,
    pub model_project: ModelProjectRef,
    pub hf: RepoMetadata,
    pub dataset_hf: Option<RepoMetadata>,
    pub import_plan: ImportPlan,
    pub dataset_plan: Option<DatasetPlan>,
    pub umie_profile: Option<UmieProfile>,
    pub model_card: String,
    pub dataset_card: Option<String>,
    pub blockers: Vec<String>,
}
