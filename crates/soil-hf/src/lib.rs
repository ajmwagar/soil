//! Bounded Hugging Face capability for Loam/Soil.
//!
//! This crate is intentionally a *planner*, not an installer:
//! - it reads public Hub metadata and pinned file manifests;
//! - it fails closed on private/gated/missing-license/quota conditions;
//! - it emits a content-addressed VFS import plan and a dataset Parquet plan;
//! - it never downloads model weights, accepts gated terms, executes remote code,
//!   publishes a repo, copies a credential, or creates a second registry.
//!
//! The canonical Hub client is the already-vendored `hf-hub` crate. The WIT
//! contract is `wit/soil-hf.wit`; host/linker wiring remains an owner-reviewed
//! follow-up.

pub mod error;
pub mod hub;
pub mod plan;
pub mod release;
pub mod types;
pub mod umie;

pub use error::{HubError, ImportBlocked};
pub use hub::Hub;
pub use plan::{dataset_plan, plan_import};
pub use release::{build_release_dry_run, dataset_card, model_card, release_manifest_json};
pub use types::{
    DatasetPlan, FileEntry, ImportAction, ImportPlan, IndexTarget, ModelProjectRef, ParquetFile,
    Quota, ReleaseDryRun, RepoKind, RepoMetadata, RepoRef, ResumePlan, UmieProfile, Verification,
};
pub use umie::{VerifiedArtifact, resolve_umie_profile};
