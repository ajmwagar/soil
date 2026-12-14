//! Final step: a fully verified staged file becomes a VFS namespace entry.
//! The trait keeps the engine testable without a VFS; the `vfs` feature wires
//! the real `fungos-vfs` implementation.

use std::path::Path;

use fungos_content::ContentId;

use crate::{Error, types::SourceProvenance};

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RegisterOutcome {
    pub path: String,
    pub content_id: ContentId,
}

pub trait ContentRegistrar: Send + Sync {
    fn register(
        &self,
        path: &str,
        staged_file: &Path,
        content_id: &ContentId,
        media_type: &str,
        provenance: &SourceProvenance,
    ) -> Result<RegisterOutcome, Error>;
}

/// A registrar that refuses to register. Useful when the host has not wired a
/// VFS yet: the download can still be verified, but it is not called complete.
#[derive(Clone, Copy, Debug, Default)]
pub struct UnavailableRegistrar;

impl ContentRegistrar for UnavailableRegistrar {
    fn register(
        &self,
        _path: &str,
        _staged_file: &Path,
        _content_id: &ContentId,
        _media_type: &str,
        _provenance: &SourceProvenance,
    ) -> Result<RegisterOutcome, Error> {
        Err(Error::Registration(
            "no content registrar is configured".into(),
        ))
    }
}

/// Real VFS registration. The VFS owns the final ContentId and namespace entry;
/// the adapter refuses if the VFS-derived id differs from the verified id.
#[cfg(feature = "vfs")]
pub struct VfsRegistrar {
    vfs: std::sync::Mutex<fungos_vfs::Vfs>,
}

#[cfg(feature = "vfs")]
impl VfsRegistrar {
    pub fn open(root: impl AsRef<Path>) -> Result<Self, Error> {
        let vfs = fungos_vfs::Vfs::open(root)
            .map_err(|error| Error::Registration(format!("open VFS: {error}")))?;
        Ok(Self {
            vfs: std::sync::Mutex::new(vfs),
        })
    }
}

#[cfg(feature = "vfs")]
impl ContentRegistrar for VfsRegistrar {
    fn register(
        &self,
        path: &str,
        staged_file: &Path,
        content_id: &ContentId,
        media_type: &str,
        _provenance: &SourceProvenance,
    ) -> Result<RegisterOutcome, Error> {
        let bytes = std::fs::read(staged_file).map_err(|error| {
            Error::Registration(format!(
                "read staged file {}: {error}",
                staged_file.display()
            ))
        })?;
        let actual = ContentId::from_bytes(&bytes);
        if &actual != content_id {
            return Err(Error::Registration(format!(
                "staged bytes changed before registration: {actual} != {content_id}"
            )));
        }
        let mut vfs = self
            .vfs
            .lock()
            .map_err(|_| Error::Registration("VFS registrar lock poisoned".into()))?;
        let entry = vfs
            .put(path, &bytes, media_type, fungos_vfs::Expect::Any)
            .map_err(|error| Error::Registration(format!("VFS put {path}: {error}")))?;
        let registered = ContentId::parse(&entry.content_id.0)
            .map_err(|error| Error::Registration(format!("VFS content id: {error}")))?;
        if registered != actual {
            return Err(Error::Registration(format!(
                "VFS registered {registered}, expected {actual}"
            )));
        }
        Ok(RegisterOutcome {
            path: entry.path,
            content_id: registered,
        })
    }
}
