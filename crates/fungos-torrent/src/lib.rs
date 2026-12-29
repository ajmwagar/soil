//! A small, bounded BitTorrent acquisition adapter for the Soil content layer.
//!
//! Scope is deliberately narrow: explicit/local peers, magnet metadata over
//! BEP 9/10, BEP 19 webseed mirrors as peer-equivalent piece sources,
//! verified pieces, resumable staging, a final VFS registration, and —
//! under an explicit, labelled seed policy (license allowlist,
//! clearnet-explicit, hard caps) — public seeding of held torrents from a
//! link-farm staging view. There is no DHT, no global route or firewall
//! mutation, and no direct fallback from a protected profile.
//!
//! The adapter is a host component, not a guest capability. It accepts typed
//! sources and returns a [`AcquisitionStatus`] whose provenance records the
//! source, info hash, trackers, licence, durability class and partial-state
//! location. Bytes only become `Complete` after every piece hash and the whole
//! file's BLAKE3 content id have been verified and registered.

mod bencode;
mod hex;
mod manager;
mod metainfo;
pub mod metrics;
mod peer;
mod registrar;
mod seed;
mod tracker;
mod transport;
mod types;
pub mod vpn;
mod webseed;

pub use manager::{AcquisitionManager, AddOutcome, ManagerConfig};
pub use metainfo::{Magnet, PieceExtent, TorrentFile, TorrentMeta};
pub use metrics::{EgressProfile, Metrics, MetricsExporter};
pub use registrar::{ContentRegistrar, RegisterOutcome, UnavailableRegistrar};
pub use seed::{
    AGGREGATE_UPLOAD_BPS, LICENSE_ALLOWLIST, MAX_SEED_PEERS, MAX_SEEDERS, PER_TORRENT_UPLOAD_BPS,
    SeedConfig, SeedManager, SeedReceipt, SeedRequest,
};
pub use tracker::{AnnounceRequest, TrackerEvent};
pub use transport::{
    FixtureTunnel, ProtectedTransport, SystemTunnelProbe, TransportProfile, TunnelProbe,
};
pub use types::{
    AcquiredFile, AcquisitionOptions, AcquisitionPhase, AcquisitionStatus, DurabilityClass,
    SourceKind, SourceProvenance, SourceSpec, StreamWindow,
};

#[cfg(feature = "vfs")]
pub use registrar::VfsRegistrar;

/// Parse a magnet URI without adding it to a manager.
pub fn parse_magnet(uri: &str) -> Result<Magnet, Error> {
    Magnet::parse(uri)
}

/// Parse `.torrent` metainfo without adding it to a manager.
pub fn parse_torrent(bytes: &[u8]) -> Result<TorrentMeta, Error> {
    TorrentMeta::parse(bytes)
}

#[cfg(test)]
mod local_tests;

#[derive(Debug, thiserror::Error)]
pub enum Error {
    #[error("bencode: {0}")]
    Bencode(String),
    #[error("invalid torrent: {0}")]
    InvalidTorrent(String),
    #[error("invalid magnet: {0}")]
    InvalidMagnet(String),
    #[error("unsupported: {0}")]
    Unsupported(String),
    #[error("transport: {0}")]
    Transport(String),
    #[error("protocol: {0}")]
    Protocol(String),
    #[error("timeout: {0}")]
    Timeout(String),
    #[error("no usable peer: {0}")]
    NoPeers(String),
    #[error("piece {piece} failed hash verification (expected {expected})")]
    HashMismatch { piece: usize, expected: String },
    #[error("downloaded content id {actual} does not match expected {expected}")]
    ContentIdMismatch { expected: String, actual: String },
    #[error("registration: {0}")]
    Registration(String),
    #[error("job {0} already exists")]
    AlreadyExists(String),
    #[error("job {0} not found")]
    NotFound(String),
    #[error("all {max_active} acquisition slots are busy")]
    Capacity { max_active: usize },
    #[error("acquisition paused")]
    Paused,
    #[error("acquisition cancelled")]
    Cancelled,
    #[error("invalid state: {0}")]
    InvalidState(String),
    #[error("internal: {0}")]
    Internal(String),
    #[error(transparent)]
    Io(#[from] std::io::Error),
    #[error(transparent)]
    Json(#[from] serde_json::Error),
}
