use std::path::PathBuf;

use hf_hub::api::sync::{Api, ApiBuilder};
use hf_hub::{Repo, RepoType};
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::error::{HubError, ImportBlocked};
use crate::types::{FileEntry, RepoKind, RepoMetadata, RepoRef};

pub const DEFAULT_ENDPOINT: &str = "https://huggingface.co";
pub const MAX_METADATA_BYTES: u64 = 128 * 1024;

#[derive(Deserialize)]
struct RawRepoInfo {
    id: String,
    #[serde(default)]
    private: bool,
    #[serde(default)]
    gated: Value,
    #[serde(default)]
    tags: Vec<String>,
    sha: String,
    #[serde(default, rename = "cardData")]
    card_data: Option<Value>,
    #[serde(default)]
    siblings: Vec<RawSibling>,
}

#[derive(Deserialize)]
struct RawSibling {
    rfilename: String,
    #[serde(default, rename = "blobId")]
    blob_id: Option<String>,
    #[serde(default)]
    size: Option<u64>,
    #[serde(default)]
    lfs: Option<RawLfs>,
    #[serde(default, rename = "xetHash")]
    xet_hash: Option<String>,
}

#[derive(Deserialize)]
struct RawLfs {
    #[serde(default)]
    sha256: Option<String>,
    #[serde(default)]
    oid: Option<String>,
    #[serde(default)]
    size: Option<u64>,
}

impl RawLfs {
    fn content_sha256(&self) -> Option<String> {
        self.sha256.clone().or_else(|| self.oid.clone())
    }
}

#[derive(Deserialize)]
struct RawTreeEntry {
    #[serde(rename = "type")]
    kind: String,
    #[serde(default)]
    oid: String,
    #[serde(default)]
    size: u64,
    path: String,
    #[serde(default)]
    lfs: Option<RawLfs>,
    #[serde(default, rename = "xetHash")]
    xet_hash: Option<String>,
}

/// Public-only Hub access. `with_token(None)` is deliberate: a private/gated
/// repo must fail closed instead of borrowing an ambient token.
pub struct Hub {
    api: Api,
    endpoint: String,
}

impl Hub {
    pub fn public() -> Result<Self, HubError> {
        let api = ApiBuilder::new()
            .with_token(None)
            .build()
            .map_err(|error| HubError::Message(error.to_string()))?;
        Ok(Self {
            api,
            endpoint: std::env::var("HF_ENDPOINT").unwrap_or_else(|_| DEFAULT_ENDPOINT.into()),
        })
    }

    fn repo(&self, kind: RepoKind, id: &str, revision: &str) -> Repo {
        let repo_type = match kind {
            RepoKind::Model => RepoType::Model,
            RepoKind::Dataset => RepoType::Dataset,
        };
        Repo::with_revision(id.to_string(), repo_type, revision.to_string())
    }

    /// Read public repo metadata and pin the exact immutable commit SHA.
    /// `revision=None` reads the default branch only to discover that SHA; the
    /// returned `repo.revision` is always the immutable SHA.
    pub fn metadata(
        &self,
        kind: RepoKind,
        id: &str,
        revision: Option<&str>,
    ) -> Result<RepoMetadata, HubError> {
        let revision = revision.unwrap_or("main");
        let repo = self.repo(kind, id, revision);
        let response = self
            .api
            .repo(repo)
            .info_request()
            .query("blobs", "true")
            .call()
            .map_err(|error| HubError::Message(error.to_string()))?;
        let raw = response
            .into_string()
            .map_err(|error| HubError::Message(error.to_string()))?;
        let tree = self.tree(kind, id, revision).ok();
        metadata_from_raw(kind, id, &raw, tree.as_deref())
    }

    /// Offline parser for the same shape, used by tests and fixture readers.
    pub fn metadata_from_json(
        kind: RepoKind,
        id: &str,
        raw: &str,
        tree_json: Option<&str>,
    ) -> Result<RepoMetadata, HubError> {
        let tree = match tree_json {
            Some(json) => Some(
                serde_json::from_str::<Vec<RawTreeEntry>>(json)?
                    .into_iter()
                    .filter(|entry| entry.kind == "file")
                    .collect::<Vec<_>>(),
            ),
            None => None,
        };
        metadata_from_raw(kind, id, raw, tree.as_deref())
    }

    fn tree(
        &self,
        kind: RepoKind,
        id: &str,
        revision: &str,
    ) -> Result<Vec<RawTreeEntry>, HubError> {
        let url = format!(
            "{}/api/{}/{}/tree/{}?recursive=true",
            self.endpoint.trim_end_matches('/'),
            kind.api_prefix(),
            id,
            revision
        );
        let response = ureq::get(&url)
            .call()
            .map_err(|error| HubError::Message(error.to_string()))?;
        let body = response
            .into_string()
            .map_err(|error| HubError::Message(error.to_string()))?;
        let entries = serde_json::from_str::<Vec<RawTreeEntry>>(&body)?;
        Ok(entries
            .into_iter()
            .filter(|entry| entry.kind == "file")
            .collect())
    }

    /// Fetch and hash one small metadata file (config/index/card) for UMIE
    /// resolution. Weights and large files are refused before download.
    pub fn metadata_sha256(
        &self,
        kind: RepoKind,
        id: &str,
        revision: &str,
        path: &str,
    ) -> Result<String, HubError> {
        let metadata = self.metadata(kind, id, Some(revision))?;
        let file = metadata
            .files
            .iter()
            .find(|file| file.path == path)
            .ok_or_else(|| HubError::Message(format!("file {path:?} not found")))?;
        if file.size > MAX_METADATA_BYTES {
            return Err(ImportBlocked::MetadataTooLarge {
                path: path.to_string(),
                size: file.size,
                limit: MAX_METADATA_BYTES,
            }
            .into());
        }
        let cache_path: PathBuf = self
            .api
            .repo(self.repo(kind, id, revision))
            .download(path)
            .map_err(|error| HubError::Message(error.to_string()))?;
        let bytes = std::fs::read(cache_path)?;
        Ok(sha256_hex(&bytes))
    }
}

fn metadata_from_raw(
    kind: RepoKind,
    id: &str,
    raw: &str,
    tree: Option<&[RawTreeEntry]>,
) -> Result<RepoMetadata, HubError> {
    let raw: RawRepoInfo = serde_json::from_str(raw)?;
    let license = license_from(&raw);
    let gated = gated_from(&raw.gated);
    let mut files = Vec::with_capacity(raw.siblings.len());
    for sibling in raw.siblings {
        let tree_entry =
            tree.and_then(|entries| entries.iter().find(|entry| entry.path == sibling.rfilename));
        let sibling_lfs = sibling.lfs.as_ref().and_then(RawLfs::content_sha256);
        let tree_lfs = tree_entry
            .and_then(|entry| entry.lfs.as_ref())
            .and_then(RawLfs::content_sha256);
        let size = sibling
            .size
            .or_else(|| sibling.lfs.as_ref().and_then(|lfs| lfs.size))
            .or_else(|| tree_entry.map(|entry| entry.size))
            .unwrap_or(0);
        files.push(FileEntry {
            path: sibling.rfilename.clone(),
            size,
            blob_id: sibling
                .blob_id
                .or_else(|| tree_entry.map(|entry| entry.oid.clone()))
                .unwrap_or_default(),
            lfs_sha256: sibling_lfs.or(tree_lfs),
            xet_hash: sibling
                .xet_hash
                .or_else(|| tree_entry.and_then(|entry| entry.xet_hash.clone())),
        });
    }
    Ok(RepoMetadata {
        repo: RepoRef {
            kind,
            id: if raw.id.is_empty() {
                id.to_string()
            } else {
                raw.id
            },
            revision: raw.sha,
        },
        private: raw.private,
        gated,
        license,
        tags: raw.tags,
        files,
    })
}

fn gated_from(value: &Value) -> bool {
    match value {
        Value::Bool(value) => *value,
        Value::String(value) => value != "false",
        _ => false,
    }
}

fn license_from(raw: &RawRepoInfo) -> Option<String> {
    raw.card_data
        .as_ref()
        .and_then(|card| card.get("license"))
        .and_then(Value::as_str)
        .map(normalize_license)
        .or_else(|| {
            raw.tags
                .iter()
                .find_map(|tag| tag.strip_prefix("license:").map(normalize_license))
        })
}

pub fn normalize_license(value: &str) -> String {
    value.trim().to_ascii_lowercase()
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    let digest = Sha256::digest(bytes);
    let mut output = String::with_capacity(digest.len() * 2);
    for byte in digest {
        use std::fmt::Write as _;
        let _ = write!(output, "{byte:02x}");
    }
    output
}
