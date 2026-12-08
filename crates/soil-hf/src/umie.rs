use serde::Deserialize;

use crate::error::HubError;
use crate::types::UmieProfile;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct VerifiedArtifact {
    pub repo_id: String,
    pub revision: String,
    pub config_sha256: String,
    pub tensor_index_sha256: String,
}

#[derive(Deserialize)]
struct RawCatalog {
    models: Vec<RawModel>,
}

#[derive(Deserialize)]
struct RawModel {
    model_id: String,
    revision: String,
    recipe: String,
    decoder_family: String,
    architecture: String,
    support_status: String,
    provenance: RawProvenance,
}

#[derive(Deserialize)]
struct RawProvenance {
    config_sha256: String,
    tensor_index_sha256: String,
}

/// Resolve a UMIE profile only when the exact public base repo, immutable
/// revision, config SHA-256 and tensor-index SHA-256 all match the pinned
/// catalog. Derived/quantized adapters remain out of scope until their lineage
/// carries the same fields.
pub fn resolve_umie_profile(
    catalog_json: &str,
    artifact: &VerifiedArtifact,
) -> Result<Option<UmieProfile>, HubError> {
    let catalog: RawCatalog = serde_json::from_str(catalog_json)?;
    Ok(catalog.models.into_iter().find_map(|model| {
        if model.model_id != artifact.repo_id
            || model.revision != artifact.revision
            || model.provenance.config_sha256 != artifact.config_sha256
            || model.provenance.tensor_index_sha256 != artifact.tensor_index_sha256
        {
            return None;
        }
        Some(UmieProfile {
            model_id: model.model_id,
            revision: model.revision,
            recipe: model.recipe,
            decoder_family: model.decoder_family,
            architecture: model.architecture,
            support_status: model.support_status,
            config_sha256: model.provenance.config_sha256,
            tensor_index_sha256: model.provenance.tensor_index_sha256,
        })
    }))
}
