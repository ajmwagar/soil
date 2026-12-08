use thiserror::Error;

#[derive(Clone, Debug, PartialEq, Eq, Error)]
pub enum ImportBlocked {
    #[error("repository is private; no authorized scoped Geode credential is wired in this slice")]
    Private,
    #[error("repository is gated; this tool does not accept gated terms")]
    Gated,
    #[error("repository has no license metadata")]
    LicenseMissing,
    #[error("license {0:?} is not in the explicit allowlist")]
    LicenseNotAllowed(String),
    #[error("quota bytes exceeded: {needed} > {limit}")]
    QuotaBytes { needed: u64, limit: u64 },
    #[error("quota files exceeded: {needed} > {limit}")]
    QuotaFiles { needed: u32, limit: u32 },
    #[error("file {0:?} has no verifiable content identity")]
    Unverifiable(String),
    #[error("metadata file {path:?} is {size} bytes, above the {limit}-byte metadata bound")]
    MetadataTooLarge { path: String, size: u64, limit: u64 },
}

#[derive(Debug, Error)]
pub enum HubError {
    #[error("{0}")]
    Message(String),
    #[error(transparent)]
    Blocked(#[from] ImportBlocked),
    #[error(transparent)]
    Json(#[from] serde_json::Error),
    #[error(transparent)]
    Io(#[from] std::io::Error),
}
