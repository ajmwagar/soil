//! Owner-authorized desired Spore set.
//!
//! This is deliberately a *selection* over an already signed catalog, not a
//! second catalog and not an install authority. The layers stay separate:
//!
//! * `spore.toml` + `spore.lock` is the immutable package identity;
//! * [`crate::Index`] is the signed publisher/store metadata;
//! * this module is the local/fleet policy that names exact revisions for a
//!   device;
//! * Loam's installed state is the observed revision;
//! * Mycelium's signed grants and owner consent remain the authority to install.
//!
//! A desired set carries no signature in this slice because no existing signed
//! producer emits one. It must therefore be supplied by an already-authorized
//! host policy path. It never grants a capability and never installs anything.
//! Callers must pass an index that they have already verified with
//! [`crate::Index::verify`]; this resolver only resolves revisions and explains
//! why a candidate was skipped.

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};

use crate::index::{Entry, Index};
use crate::{Error, Result, digest};

pub const SCHEMA: u32 = 1;

/// One device's desired Spore set, expressed against one source.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DesiredSet {
    pub schema: u32,
    /// The store source whose signed index this set resolves against.
    pub source: String,
    /// Device class the set is for: `desktop`, `laptop`, `phone`, ...
    pub device: String,
    /// Exact revisions. A version range is not an identity and is refused.
    #[serde(default)]
    pub packages: Vec<DesiredPackage>,
}

/// One exact package revision selected by the owner.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DesiredPackage {
    pub spore_id: String,
    /// Exact `spore.lock` digest.
    pub digest: String,
    /// Optional display/consistency check; the digest is the identity.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub version: Option<String>,
}

/// Why a desired package did not resolve to an installable catalog entry.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SkipReason {
    /// The source does not currently list this id (including yanked entries).
    NotInCatalog,
    /// The catalog lists the id, but not at the exact requested digest.
    DigestMismatch { found: String },
    /// The entry exists but does not name this device class.
    WrongDevice { devices: Vec<String> },
    /// The optional version label disagrees with the exact digest entry.
    VersionMismatch { found: String },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Skipped {
    pub spore_id: String,
    pub digest: String,
    pub reason: SkipReason,
}

/// The exact catalog entries this device is allowed to stage.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Resolved {
    pub source: String,
    pub device: String,
    pub packages: BTreeMap<String, Entry>,
    pub skipped: Vec<Skipped>,
}

impl DesiredSet {
    pub fn parse(source: &str) -> Result<Self> {
        let desired: Self =
            serde_json::from_str(source).map_err(|error| Error::Json(error.to_string()))?;
        desired.validate()?;
        Ok(desired)
    }

    pub fn validate(&self) -> Result<()> {
        if self.schema != SCHEMA {
            return Err(Error::Invalid(format!(
                "desired-set schema {} is not {SCHEMA}",
                self.schema
            )));
        }
        if self.source.trim().is_empty() {
            return Err(Error::Invalid("desired set has no source".into()));
        }
        if self.device.trim().is_empty() {
            return Err(Error::Invalid("desired set has no device class".into()));
        }
        let mut ids = BTreeSet::new();
        for package in &self.packages {
            if package.spore_id.trim().is_empty() {
                return Err(Error::Invalid("desired package has no spore_id".into()));
            }
            if !digest(&package.digest) {
                return Err(Error::Invalid(format!(
                    "{}: desired digest is not a sha256",
                    package.spore_id
                )));
            }
            if !ids.insert(package.spore_id.as_str()) {
                return Err(Error::Invalid(format!(
                    "{} appears twice in the desired set",
                    package.spore_id
                )));
            }
        }
        Ok(())
    }

    /// Resolve exact revisions against one catalog.
    ///
    /// The caller must have verified `index` first. This function performs no
    /// signature verification, no network access and no installation.
    pub fn resolve(&self, index: &Index) -> Result<Resolved> {
        self.validate()?;
        if index.source != self.source {
            return Err(Error::Invalid(format!(
                "desired source {:?} does not match index source {:?}",
                self.source, index.source
            )));
        }
        let catalog = index.catalog();
        let mut packages = BTreeMap::new();
        let mut skipped = Vec::new();
        for wanted in &self.packages {
            let Some(entry) = catalog.get(&wanted.spore_id) else {
                skipped.push(Skipped {
                    spore_id: wanted.spore_id.clone(),
                    digest: wanted.digest.clone(),
                    reason: SkipReason::NotInCatalog,
                });
                continue;
            };
            if entry.digest != wanted.digest {
                skipped.push(Skipped {
                    spore_id: wanted.spore_id.clone(),
                    digest: wanted.digest.clone(),
                    reason: SkipReason::DigestMismatch {
                        found: entry.digest.clone(),
                    },
                });
                continue;
            }
            if !entry.devices.is_empty()
                && !entry.devices.iter().any(|device| device == &self.device)
            {
                skipped.push(Skipped {
                    spore_id: wanted.spore_id.clone(),
                    digest: wanted.digest.clone(),
                    reason: SkipReason::WrongDevice {
                        devices: entry.devices.clone(),
                    },
                });
                continue;
            }
            if let Some(version) = &wanted.version
                && version != &entry.version
            {
                skipped.push(Skipped {
                    spore_id: wanted.spore_id.clone(),
                    digest: wanted.digest.clone(),
                    reason: SkipReason::VersionMismatch {
                        found: entry.version.clone(),
                    },
                });
                continue;
            }
            packages.insert(wanted.spore_id.clone(), entry.clone());
        }
        skipped.sort_by(|left, right| left.spore_id.cmp(&right.spore_id));
        Ok(Resolved {
            source: self.source.clone(),
            device: self.device.clone(),
            packages,
            skipped,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::index::{EntryKind, Index};

    const CID: &str = "ipfs://bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi";
    const D0: &str = "0000000000000000000000000000000000000000000000000000000000000000";
    const D1: &str = "1111111111111111111111111111111111111111111111111111111111111111";

    fn entry(seq: u64, id: &str, version: &str, digest: &str, devices: &[&str]) -> Entry {
        Entry {
            seq,
            kind: EntryKind::Add,
            spore_id: id.into(),
            version: version.into(),
            digest: digest.into(),
            package: CID.into(),
            listing: None,
            module: None,
            ui: None,
            grants: vec![],
            system: None,
            devices: devices.iter().map(|device| (*device).into()).collect(),
            publisher: None,
            publisher_key: None,
            signature: String::new(),
        }
    }

    fn index(entries: Vec<Entry>) -> Index {
        Index::seal("test", entries)
    }

    fn wanted(id: &str, digest: &str, version: Option<&str>) -> DesiredPackage {
        DesiredPackage {
            spore_id: id.into(),
            digest: digest.into(),
            version: version.map(str::to_owned),
        }
    }

    #[test]
    fn resolves_only_exact_digests_for_the_named_device() {
        let catalog = index(vec![
            entry(1, "dev.demo.one", "0.1.0", D0, &["desktop", "laptop"]),
            entry(2, "dev.demo.two", "0.1.0", D1, &["phone"]),
        ]);
        let desired = DesiredSet {
            schema: SCHEMA,
            source: "test".into(),
            device: "desktop".into(),
            packages: vec![
                wanted("dev.demo.one", D0, Some("0.1.0")),
                wanted("dev.demo.two", D1, Some("0.1.0")),
            ],
        };
        let resolved = desired.resolve(&catalog).unwrap();
        assert!(resolved.packages.contains_key("dev.demo.one"));
        assert!(!resolved.packages.contains_key("dev.demo.two"));
        assert_eq!(resolved.skipped.len(), 1);
        assert!(matches!(
            resolved.skipped[0].reason,
            SkipReason::WrongDevice { .. }
        ));
    }

    #[test]
    fn a_different_digest_is_not_the_same_revision() {
        let catalog = index(vec![entry(1, "dev.demo.one", "0.2.0", D1, &[])]);
        let desired = DesiredSet {
            schema: SCHEMA,
            source: "test".into(),
            device: "desktop".into(),
            packages: vec![wanted("dev.demo.one", D0, None)],
        };
        let resolved = desired.resolve(&catalog).unwrap();
        assert!(resolved.packages.is_empty());
        assert!(matches!(
            resolved.skipped[0].reason,
            SkipReason::DigestMismatch { .. }
        ));
    }

    #[test]
    fn a_yanked_or_unlisted_revision_is_not_resolved() {
        let mut yank = entry(2, "dev.demo.one", "0.2.0", D1, &[]);
        yank.kind = EntryKind::Yank;
        let catalog = index(vec![entry(1, "dev.demo.one", "0.1.0", D0, &[]), yank]);
        let desired = DesiredSet {
            schema: SCHEMA,
            source: "test".into(),
            device: "desktop".into(),
            packages: vec![wanted("dev.demo.one", D0, None)],
        };
        let resolved = desired.resolve(&catalog).unwrap();
        assert!(resolved.packages.is_empty());
        assert!(matches!(
            resolved.skipped[0].reason,
            SkipReason::NotInCatalog
        ));
    }

    #[test]
    fn a_copied_index_is_metadata_only_and_resolves_the_same_revision() {
        let source = index(vec![entry(1, "dev.demo.one", "0.1.0", D0, &["desktop"])]);
        // A second node receives only the signed index bytes. No package tar is
        // present; the resolver can still name the exact revision.
        let copied: Index = serde_json::from_str(&serde_json::to_string(&source).unwrap()).unwrap();
        let desired = DesiredSet {
            schema: SCHEMA,
            source: "test".into(),
            device: "desktop".into(),
            packages: vec![wanted("dev.demo.one", D0, Some("0.1.0"))],
        };
        let left = desired.resolve(&source).unwrap();
        let right = desired.resolve(&copied).unwrap();
        assert_eq!(left, right);
        assert_eq!(right.packages["dev.demo.one"].package, CID);
    }

    #[test]
    fn source_mismatch_and_duplicate_selectors_fail_before_resolution() {
        let catalog = index(vec![entry(1, "dev.demo.one", "0.1.0", D0, &[])]);
        let wrong_source = DesiredSet {
            schema: SCHEMA,
            source: "other".into(),
            device: "desktop".into(),
            packages: vec![wanted("dev.demo.one", D0, None)],
        };
        assert!(wrong_source.resolve(&catalog).is_err());

        let duplicate = DesiredSet {
            schema: SCHEMA,
            source: "test".into(),
            device: "desktop".into(),
            packages: vec![
                wanted("dev.demo.one", D0, None),
                wanted("dev.demo.one", D0, None),
            ],
        };
        assert!(duplicate.resolve(&catalog).is_err());
    }
}
