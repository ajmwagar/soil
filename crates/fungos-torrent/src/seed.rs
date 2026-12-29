//! Public seeding for held, indexed torrents (Pirate Face packs on Spark).
//!
//! One listener serves every seeding torrent, routed by handshake infohash.
//! Pieces are read from a link-farm staging view: `source_root` holds the
//! torrent's files at their torrent-relative paths (hardlinks/symlinks to
//! the held bytes, so seeding adds zero new disk bytes); `.pad/*` extents
//! are synthesized zeros and never read from disk. Nothing here repacks,
//! renames, or splits a swarm: `info_bytes` are retained verbatim and
//! served over BEP 9/10 `ut_metadata`.
//!
//! Policy is fail-closed and recorded in every receipt: license must be on
//! the allowlist, terms-gated content is refused, egress must be labelled
//! `clearnet-explicit`, and caps are maxima the config cannot exceed
//! (max 4 seeders, 20 Mbit/s aggregate, 10 Mbit/s per torrent, 32 peers).
//! Guards auto-pause on inference activity (hook), disk watermark, and the
//! 7-day / 500 GB review budget. Receipts and metrics are aggregate only:
//! no peer address or peer id is retained beyond a live connection.

use std::{
    collections::{BTreeMap, HashMap},
    fs::File,
    io::{Read, Seek, SeekFrom, Write},
    net::{SocketAddr, TcpListener, TcpStream},
    path::{Path, PathBuf},
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering},
    },
    thread,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use serde::{Deserialize, Serialize};

use crate::{
    Error, bencode, hex,
    metainfo::TorrentMeta,
    metrics::{EgressProfile, Metrics},
    peer::{self, Message},
    tracker::{self, AnnounceRequest, TrackerEvent},
    transport::{SystemTunnelProbe, TransportProfile},
};

/// Licenses that may be seeded. Anything else (including unknown) refuses.
pub const LICENSE_ALLOWLIST: &[&str] = &[
    "MIT",
    "Apache-2.0",
    "CC0-1.0",
    "CC-BY-4.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
];
/// Hard cap on simultaneously seeding torrents (scarcest-first selection
/// is the caller's; the engine enforces the bound).
pub const MAX_SEEDERS: usize = 4;
/// 20 Mbit/s aggregate upload cap across all seeders.
pub const AGGREGATE_UPLOAD_BPS: u64 = 2_500_000;
/// 10 Mbit/s upload cap per seeding torrent.
pub const PER_TORRENT_UPLOAD_BPS: u64 = 1_250_000;
/// Hard cap on connected seed peers per torrent.
pub const MAX_SEED_PEERS: usize = 32;
const MAX_BLOCK: usize = 128 * 1024;
const OUR_UT_METADATA_ID: u8 = 2;
const METADATA_PIECE: usize = 16 * 1024;

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SeedConfig {
    pub listen_addr: SocketAddr,
    pub max_peers: usize,
    pub max_unchoked: usize,
    pub aggregate_upload_bps: u64,
    pub per_torrent_upload_bps: u64,
    pub per_peer_upload_bps: u64,
    /// Review budget: auto-pause once this many bytes have been served.
    pub max_uploaded_bytes: u64,
    /// Review budget: auto-pause after this many seconds of seeding.
    pub max_duration_secs: u64,
    /// Hard stop when the source filesystem reaches this used percent.
    pub disk_limit_percent: u8,
    pub announce_interval_secs: u64,
    pub choke_interval_ms: u64,
    /// Hash-verify every piece from the staging view before serving.
    pub verify_pieces: bool,
    /// Dial tracker-discovered peers outbound (helps behind NAT).
    pub dial_tracker_peers: bool,
}

impl Default for SeedConfig {
    fn default() -> Self {
        Self {
            listen_addr: "0.0.0.0:6881".parse().expect("static addr"),
            max_peers: MAX_SEED_PEERS,
            max_unchoked: 4,
            aggregate_upload_bps: AGGREGATE_UPLOAD_BPS,
            per_torrent_upload_bps: PER_TORRENT_UPLOAD_BPS,
            per_peer_upload_bps: PER_TORRENT_UPLOAD_BPS,
            max_uploaded_bytes: 500_000_000_000,
            max_duration_secs: 7 * 24 * 60 * 60,
            disk_limit_percent: 85,
            announce_interval_secs: 1800,
            choke_interval_ms: 10_000,
            verify_pieces: true,
            dial_tracker_peers: true,
        }
    }
}

impl SeedConfig {
    pub fn validate(&self) -> Result<(), Error> {
        if self.max_peers == 0 || self.max_peers > MAX_SEED_PEERS {
            return Err(Error::InvalidState(format!(
                "seed max_peers must be 1..={MAX_SEED_PEERS}"
            )));
        }
        if self.max_unchoked == 0 || self.max_unchoked > self.max_peers {
            return Err(Error::InvalidState(
                "seed max_unchoked must be 1..=max_peers".into(),
            ));
        }
        if self.aggregate_upload_bps == 0 || self.aggregate_upload_bps > AGGREGATE_UPLOAD_BPS {
            return Err(Error::InvalidState(format!(
                "seed aggregate_upload_bps must be 1..={AGGREGATE_UPLOAD_BPS} (20 Mbit/s cap)"
            )));
        }
        if self.per_torrent_upload_bps == 0 || self.per_torrent_upload_bps > PER_TORRENT_UPLOAD_BPS
        {
            return Err(Error::InvalidState(format!(
                "seed per_torrent_upload_bps must be 1..={PER_TORRENT_UPLOAD_BPS} (10 Mbit/s cap)"
            )));
        }
        if self.per_peer_upload_bps == 0 || self.per_peer_upload_bps > self.per_torrent_upload_bps {
            return Err(Error::InvalidState(
                "seed per_peer_upload_bps must be 1..=per_torrent_upload_bps".into(),
            ));
        }
        if self.disk_limit_percent == 0 || self.disk_limit_percent > 100 {
            return Err(Error::InvalidState(
                "seed disk_limit_percent must be 1..=100".into(),
            ));
        }
        if self.max_uploaded_bytes == 0 || self.max_duration_secs == 0 {
            return Err(Error::InvalidState(
                "seed review budget must be non-zero".into(),
            ));
        }
        Ok(())
    }
}

/// One explicit seed request. Every field is recorded in the receipt.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SeedRequest {
    /// Link-farm staging view holding the torrent's files.
    pub source_root: PathBuf,
    pub license: String,
    /// Must be `clearnet-explicit` in v1; recorded on every surface.
    pub egress: String,
    /// Terms-gated content is never seeded and terms are never accepted.
    #[serde(default)]
    pub terms_gated: bool,
    /// Extra trackers beyond the torrent's own.
    #[serde(default)]
    pub trackers: Vec<String>,
    #[serde(default)]
    pub config: SeedConfig,
}

impl SeedRequest {
    pub fn validate(&self) -> Result<(), Error> {
        if self.terms_gated {
            return Err(Error::InvalidState(
                "terms-gated content is excluded from seeding".into(),
            ));
        }
        if !LICENSE_ALLOWLIST.contains(&self.license.as_str()) {
            return Err(Error::InvalidState(format!(
                "license {:?} is not on the seeding allowlist {LICENSE_ALLOWLIST:?}",
                self.license
            )));
        }
        if self.egress != "clearnet-explicit" {
            return Err(Error::InvalidState(format!(
                "seed egress must be labelled clearnet-explicit, got {:?}",
                self.egress
            )));
        }
        self.config.validate()
    }
}

/// Aggregate seed receipt. No peer addresses, ever.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SeedReceipt {
    pub info_hash: String,
    /// verifying | running | paused | stopped
    pub state: String,
    pub license: String,
    pub egress: String,
    pub listen_addr: String,
    pub peers_connected: usize,
    pub peers_peak: usize,
    pub uploaded_bytes: u64,
    pub rejected_requests: u64,
    pub aggregate_upload_bps: u64,
    pub per_torrent_upload_bps: u64,
    pub max_peers: usize,
    pub started_at_ms: u64,
    pub updated_at_ms: u64,
    pub reason: Option<String>,
}

/// Token bucket. Burst is a quarter second of rate (bounded), so a cap
/// measured over a few seconds is the cap that was configured.
pub(crate) struct RateLimiter {
    rate_bps: u64,
    capacity: f64,
    state: Mutex<(f64, Instant)>,
}

impl RateLimiter {
    pub(crate) fn new(rate_bps: u64) -> Self {
        let capacity = (rate_bps as f64 / 4.0).clamp(16_384.0, 262_144.0);
        Self {
            rate_bps,
            capacity,
            state: Mutex::new((capacity, Instant::now())),
        }
    }

    /// Wait until `bytes` may be sent. Returns false when `stop` flips.
    pub(crate) fn acquire(&self, bytes: usize, stop: &dyn Fn() -> bool) -> bool {
        loop {
            if stop() {
                return false;
            }
            let wait = {
                let mut state = self.state.lock().unwrap_or_else(|p| p.into_inner());
                let now = Instant::now();
                let elapsed = now.duration_since(state.1).as_secs_f64();
                state.0 = (state.0 + elapsed * self.rate_bps as f64).min(self.capacity);
                state.1 = now;
                if state.0 >= bytes as f64 {
                    state.0 -= bytes as f64;
                    return true;
                }
                let deficit = bytes as f64 - state.0;
                Duration::from_secs_f64(deficit / self.rate_bps as f64)
            };
            thread::sleep(wait.min(Duration::from_millis(50)));
        }
    }
}

/// Piece bytes from the link-farm staging view, via torrent file extents.
pub(crate) struct PieceSource {
    meta: Arc<TorrentMeta>,
    root: PathBuf,
    files: Vec<Option<Mutex<File>>>,
}

impl PieceSource {
    pub(crate) fn open(meta: Arc<TorrentMeta>, root: &Path) -> Result<Self, Error> {
        let mut files = Vec::with_capacity(meta.files.len());
        for file in &meta.files {
            if is_pad(file) {
                files.push(None);
                continue;
            }
            let path = resolve_file_path(&meta, root, file).ok_or_else(|| {
                Error::InvalidState(format!(
                    "seed staging view {} is missing {}",
                    root.display(),
                    file.relative_path()
                ))
            })?;
            let handle = File::open(&path)?;
            let length = handle.metadata()?.len();
            if length != file.length {
                return Err(Error::InvalidState(format!(
                    "seed staging file {} is {length} bytes, torrent wants {}",
                    path.display(),
                    file.length
                )));
            }
            files.push(Some(Mutex::new(handle)));
        }
        Ok(Self {
            meta,
            root: root.to_path_buf(),
            files,
        })
    }

    pub(crate) fn read_block(
        &self,
        index: usize,
        begin: usize,
        length: usize,
    ) -> Result<Vec<u8>, Error> {
        let piece_size = self.meta.piece_size(index);
        if begin >= piece_size || length == 0 || begin + length > piece_size {
            return Err(Error::Protocol(format!(
                "block {index}:{begin}+{length} outside piece of {piece_size}"
            )));
        }
        let mut block = vec![0u8; length];
        for extent in self.meta.piece_extents(index) {
            let extent_start = extent.piece_offset;
            let extent_end = extent_start + extent.length;
            let start = extent_start.max(begin);
            let end = extent_end.min(begin + length);
            if start >= end {
                continue;
            }
            let Some(handle) = &self.files[extent.file_index] else {
                continue; // .pad extent: zeros already
            };
            let mut handle = handle.lock().unwrap_or_else(|p| p.into_inner());
            handle.seek(SeekFrom::Start(
                extent.file_offset + (start - extent_start) as u64,
            ))?;
            handle.read_exact(&mut block[start - begin..end - begin])?;
        }
        Ok(block)
    }

    pub(crate) fn verify_all(&self, stop: &dyn Fn() -> bool) -> Result<(), Error> {
        for index in 0..self.meta.piece_count() {
            if stop() {
                return Err(Error::Paused);
            }
            let piece = self.read_block(index, 0, self.meta.piece_size(index))?;
            if !self.meta.verify_piece(index, &piece) {
                return Err(Error::InvalidState(format!(
                    "seed staging piece {index} fails hash verification; refusing to seed"
                )));
            }
        }
        Ok(())
    }

    pub(crate) fn root(&self) -> &Path {
        &self.root
    }
}

fn is_pad(file: &crate::metainfo::TorrentFile) -> bool {
    file.path.first().is_some_and(|part| part == ".pad")
}

fn resolve_file_path(
    meta: &TorrentMeta,
    root: &Path,
    file: &crate::metainfo::TorrentFile,
) -> Option<PathBuf> {
    if !meta.multi_file && root.is_file() {
        return Some(root.to_path_buf());
    }
    let relative: PathBuf = file.path.iter().collect();
    let direct = root.join(&relative);
    if direct.is_file() {
        return Some(direct);
    }
    // Staging view may keep the torrent-name directory as its root entry.
    let nested = root.join(&meta.file_name).join(&relative);
    if nested.is_file() {
        return Some(nested);
    }
    None
}

/// Used percent of the filesystem holding `path` (df semantics), if known.
pub(crate) fn disk_usage_percent(path: &Path) -> Option<u8> {
    #[cfg(unix)]
    {
        let stat = nix::sys::statvfs::statvfs(path).ok()?;
        let blocks = stat.blocks() as u128;
        let free = stat.blocks_free() as u128;
        let available = stat.blocks_available() as u128;
        let used = blocks.saturating_sub(free);
        let denominator = used + available;
        if denominator == 0 {
            return None;
        }
        Some(((used * 100) / denominator).min(100) as u8)
    }
    #[cfg(not(unix))]
    {
        let _ = path;
        None
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum SeedState {
    Verifying,
    Running,
    Paused,
    Stopped,
}

impl SeedState {
    fn label(self) -> &'static str {
        match self {
            Self::Verifying => "verifying",
            Self::Running => "running",
            Self::Paused => "paused",
            Self::Stopped => "stopped",
        }
    }
}

struct PeerState {
    id: u64,
    peer_id: [u8; 20],
    interested: AtomicBool,
    choked: AtomicBool,
    served_window: AtomicU64,
    writer: Mutex<TcpStream>,
    limiter: RateLimiter,
}

struct SeedTorrent {
    meta: Arc<TorrentMeta>,
    source: Arc<PieceSource>,
    request: SeedRequest,
    peer_id: [u8; 20],
    state: Mutex<SeedState>,
    reason: Mutex<Option<String>>,
    peers: Mutex<HashMap<u64, Arc<PeerState>>>,
    uploaded: AtomicU64,
    peers_peak: AtomicUsize,
    rejected: AtomicU64,
    started_at_ms: u64,
    started: Instant,
    bound_addr: Mutex<Option<SocketAddr>>,
    limiter: Arc<RateLimiter>,
    next_peer: AtomicU64,
    optimistic_cursor: AtomicUsize,
}

impl SeedTorrent {
    fn state(&self) -> SeedState {
        *self.state.lock().unwrap_or_else(|p| p.into_inner())
    }

    fn set_state(&self, state: SeedState, reason: Option<String>) {
        *self.state.lock().unwrap_or_else(|p| p.into_inner()) = state;
        *self.reason.lock().unwrap_or_else(|p| p.into_inner()) = reason;
    }

    fn peers_connected(&self) -> usize {
        self.peers.lock().unwrap_or_else(|p| p.into_inner()).len()
    }

    fn receipt(&self, listen_addr: SocketAddr) -> SeedReceipt {
        let listen_addr = self
            .bound_addr
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .unwrap_or(listen_addr);
        SeedReceipt {
            info_hash: self.meta.info_hash_hex(),
            state: self.state().label().to_owned(),
            license: self.request.license.clone(),
            egress: self.request.egress.clone(),
            listen_addr: listen_addr.to_string(),
            peers_connected: self.peers_connected(),
            peers_peak: self.peers_peak.load(Ordering::SeqCst),
            uploaded_bytes: self.uploaded.load(Ordering::SeqCst),
            rejected_requests: self.rejected.load(Ordering::SeqCst),
            aggregate_upload_bps: self.request.config.aggregate_upload_bps,
            per_torrent_upload_bps: self.request.config.per_torrent_upload_bps,
            max_peers: self.request.config.max_peers,
            started_at_ms: self.started_at_ms,
            updated_at_ms: now_ms(),
            reason: self
                .reason
                .lock()
                .unwrap_or_else(|p| p.into_inner())
                .clone(),
        }
    }

    fn disconnect_peers(&self) {
        let peers: Vec<Arc<PeerState>> = self
            .peers
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .drain()
            .map(|(_, peer)| peer)
            .collect();
        for peer in peers {
            if let Ok(writer) = peer.writer.lock() {
                let _ = writer.shutdown(std::net::Shutdown::Both);
            }
        }
    }
}

/// Owns every seeding torrent plus the shared listener and aggregate cap.
pub struct SeedManager {
    torrents: Mutex<BTreeMap<String, Arc<SeedTorrent>>>,
    listener_addr: Mutex<Option<SocketAddr>>,
    aggregate_limiter: Mutex<Option<Arc<RateLimiter>>>,
    metrics: Arc<Metrics>,
    inference_busy: Arc<dyn Fn() -> bool + Send + Sync>,
}

impl SeedManager {
    pub fn new(
        metrics: Arc<Metrics>,
        inference_busy: Arc<dyn Fn() -> bool + Send + Sync>,
    ) -> Arc<Self> {
        Arc::new(Self {
            torrents: Mutex::new(BTreeMap::new()),
            listener_addr: Mutex::new(None),
            aggregate_limiter: Mutex::new(None),
            metrics,
            inference_busy,
        })
    }

    pub fn receipt(&self, info_hash: &str) -> Option<SeedReceipt> {
        let torrent = self
            .torrents
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .get(info_hash)
            .cloned()?;
        Some(torrent.receipt(self.listen_addr()))
    }

    pub fn receipts(&self) -> Vec<SeedReceipt> {
        let torrents: Vec<Arc<SeedTorrent>> = self
            .torrents
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .values()
            .cloned()
            .collect();
        torrents
            .iter()
            .map(|torrent| torrent.receipt(self.listen_addr()))
            .collect()
    }

    pub fn any_running(&self) -> bool {
        self.torrents
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .values()
            .any(|torrent| torrent.state() == SeedState::Running)
    }

    pub fn active_count(&self) -> usize {
        self.torrents
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .values()
            .filter(|torrent| torrent.state() != SeedState::Stopped)
            .count()
    }

    fn listen_addr(&self) -> SocketAddr {
        self.listener_addr
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .unwrap_or_else(|| "0.0.0.0:6881".parse().expect("static addr"))
    }

    fn aggregate_limiter(&self, config: &SeedConfig) -> Arc<RateLimiter> {
        let mut slot = self
            .aggregate_limiter
            .lock()
            .unwrap_or_else(|p| p.into_inner());
        // The tightest configured aggregate wins; a later seeder can only
        // lower the shared cap, never raise it past an earlier receipt.
        match &*slot {
            Some(existing) if existing.rate_bps <= config.aggregate_upload_bps => {
                Arc::clone(existing)
            }
            _ => {
                let limiter = Arc::new(RateLimiter::new(config.aggregate_upload_bps));
                *slot = Some(Arc::clone(&limiter));
                limiter
            }
        }
    }
}

impl SeedManager {
    /// Start (or resume) seeding one torrent. Verification runs on a
    /// background thread; the torrent accepts peers only once every piece
    /// hash checks out (`state` moves verifying -> running).
    pub fn start(
        self: &Arc<Self>,
        meta: Arc<TorrentMeta>,
        request: SeedRequest,
        uploaded_so_far: u64,
    ) -> Result<SeedReceipt, Error> {
        request.validate()?;
        let info_hash = meta.info_hash_hex();
        {
            let torrents = self.torrents.lock().unwrap_or_else(|p| p.into_inner());
            if let Some(existing) = torrents.get(&info_hash) {
                match existing.state() {
                    SeedState::Running | SeedState::Verifying => {
                        return Ok(existing.receipt(self.listen_addr()));
                    }
                    SeedState::Paused | SeedState::Stopped => {}
                }
            } else if torrents
                .values()
                .filter(|torrent| torrent.state() != SeedState::Stopped)
                .count()
                >= MAX_SEEDERS
            {
                return Err(Error::Capacity {
                    max_active: MAX_SEEDERS,
                });
            }
        }
        if let Some(percent) = disk_usage_percent(&request.source_root)
            && percent >= request.config.disk_limit_percent
        {
            return Err(Error::InvalidState(format!(
                "disk_limit: source filesystem is {percent}% used, hard stop at {}%",
                request.config.disk_limit_percent
            )));
        }
        let source = Arc::new(PieceSource::open(Arc::clone(&meta), &request.source_root)?);
        let torrent = Arc::new(SeedTorrent {
            meta,
            source,
            limiter: Arc::new(RateLimiter::new(request.config.per_torrent_upload_bps)),
            request,
            peer_id: peer::local_peer_id(),
            state: Mutex::new(SeedState::Verifying),
            reason: Mutex::new(None),
            peers: Mutex::new(HashMap::new()),
            uploaded: AtomicU64::new(uploaded_so_far),
            peers_peak: AtomicUsize::new(0),
            rejected: AtomicU64::new(0),
            started_at_ms: now_ms(),
            started: Instant::now(),
            bound_addr: Mutex::new(None),
            next_peer: AtomicU64::new(1),
            optimistic_cursor: AtomicUsize::new(0),
        });
        self.torrents
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .insert(info_hash, Arc::clone(&torrent));
        self.ensure_listener(torrent.request.config.listen_addr)?;
        *torrent.bound_addr.lock().unwrap_or_else(|p| p.into_inner()) = Some(self.listen_addr());
        let receipt = torrent.receipt(self.listen_addr());
        let manager = Arc::clone(self);
        thread::Builder::new()
            .name(format!("seed-{}", &torrent.meta.info_hash_hex()[..8]))
            .spawn(move || manager.run_torrent(torrent))
            .map_err(Error::Io)?;
        Ok(receipt)
    }

    pub fn pause(self: &Arc<Self>, info_hash: &str, reason: &str) -> Result<SeedReceipt, Error> {
        let torrent = self.torrent(info_hash)?;
        self.pause_torrent(&torrent, reason);
        Ok(torrent.receipt(self.listen_addr()))
    }

    pub fn stop(self: &Arc<Self>, info_hash: &str) -> Result<SeedReceipt, Error> {
        let torrent = self.torrent(info_hash)?;
        let was_active = torrent.state() != SeedState::Stopped;
        torrent.set_state(SeedState::Stopped, Some("stopped_by_operator".into()));
        torrent.disconnect_peers();
        if was_active {
            self.announce(&torrent, TrackerEvent::Stopped);
        }
        let receipt = torrent.receipt(self.listen_addr());
        self.torrents
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .remove(info_hash);
        Ok(receipt)
    }

    fn torrent(&self, info_hash: &str) -> Result<Arc<SeedTorrent>, Error> {
        self.torrents
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .get(info_hash)
            .cloned()
            .ok_or_else(|| Error::NotFound(info_hash.to_owned()))
    }

    fn pause_torrent(self: &Arc<Self>, torrent: &Arc<SeedTorrent>, reason: &str) {
        if torrent.state() == SeedState::Stopped {
            return;
        }
        let was_running = torrent.state() == SeedState::Running;
        torrent.set_state(SeedState::Paused, Some(reason.to_owned()));
        torrent.disconnect_peers();
        if was_running {
            self.announce(torrent, TrackerEvent::Stopped);
        }
    }

    fn ensure_listener(self: &Arc<Self>, wanted: SocketAddr) -> Result<(), Error> {
        {
            let current = self.listener_addr.lock().unwrap_or_else(|p| p.into_inner());
            if let Some(addr) = *current {
                if addr.port() == wanted.port() || wanted.port() == 0 {
                    return Ok(());
                }
                return Err(Error::InvalidState(format!(
                    "seed listener already bound at {addr}; one listen address per manager"
                )));
            }
        }
        let socket = socket2::Socket::new(
            if wanted.is_ipv6() {
                socket2::Domain::IPV6
            } else {
                socket2::Domain::IPV4
            },
            socket2::Type::STREAM,
            Some(socket2::Protocol::TCP),
        )?;
        socket.set_reuse_address(true)?;
        socket.bind(&wanted.into())?;
        socket.listen(64)?;
        let listener: TcpListener = socket.into();
        let addr = listener.local_addr()?;
        listener.set_nonblocking(true)?;
        *self.listener_addr.lock().unwrap_or_else(|p| p.into_inner()) = Some(addr);
        let manager = Arc::clone(self);
        thread::Builder::new()
            .name("seed-listener".into())
            .spawn(move || manager.accept_loop(listener))
            .map_err(Error::Io)?;
        Ok(())
    }

    fn accept_loop(self: Arc<Self>, listener: TcpListener) {
        loop {
            let any_active = self
                .torrents
                .lock()
                .unwrap_or_else(|p| p.into_inner())
                .values()
                .any(|torrent| {
                    matches!(torrent.state(), SeedState::Running | SeedState::Verifying)
                });
            if !any_active {
                break;
            }
            match listener.accept() {
                Ok((stream, _)) => {
                    let manager = Arc::clone(&self);
                    thread::spawn(move || manager.serve_inbound(stream));
                }
                Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                    thread::sleep(Duration::from_millis(50));
                }
                Err(_) => break,
            }
        }
        *self.listener_addr.lock().unwrap_or_else(|p| p.into_inner()) = None;
    }

    fn run_torrent(self: Arc<Self>, torrent: Arc<SeedTorrent>) {
        if torrent.request.config.verify_pieces {
            let stop = || torrent.state() != SeedState::Verifying;
            if let Err(error) = torrent.source.verify_all(&stop) {
                if torrent.state() == SeedState::Verifying {
                    torrent.set_state(SeedState::Paused, Some(format!("verify_failed: {error}")));
                }
                return;
            }
        }
        if torrent.state() != SeedState::Verifying {
            return;
        }
        torrent.set_state(SeedState::Running, None);
        self.announce(&torrent, TrackerEvent::Started);
        let choke_interval =
            Duration::from_millis(torrent.request.config.choke_interval_ms.max(50));
        let mut last_choke = Instant::now();
        let mut last_announce = Instant::now();
        let mut last_guard = Instant::now();
        while torrent.state() == SeedState::Running {
            thread::sleep(Duration::from_millis(50));
            if last_guard.elapsed() >= Duration::from_secs(1) {
                last_guard = Instant::now();
                if let Some(reason) = self.guard_reason(&torrent) {
                    self.pause_torrent(&torrent, &reason);
                    return;
                }
            }
            if last_choke.elapsed() >= choke_interval {
                last_choke = Instant::now();
                rechoke(&torrent, true);
            }
            if last_announce.elapsed()
                >= Duration::from_secs(torrent.request.config.announce_interval_secs.max(30))
            {
                last_announce = Instant::now();
                self.announce(&torrent, TrackerEvent::None);
            }
        }
    }

    fn guard_reason(&self, torrent: &SeedTorrent) -> Option<String> {
        if (self.inference_busy)() {
            return Some("inference_active".into());
        }
        if let Some(percent) = disk_usage_percent(torrent.source.root())
            && percent >= torrent.request.config.disk_limit_percent
        {
            return Some(format!(
                "disk_limit: {percent}% used, hard stop at {}%",
                torrent.request.config.disk_limit_percent
            ));
        }
        if torrent.uploaded.load(Ordering::SeqCst) >= torrent.request.config.max_uploaded_bytes {
            return Some("review_required: upload budget reached".into());
        }
        if torrent.started.elapsed().as_secs() >= torrent.request.config.max_duration_secs {
            return Some("review_required: seed duration budget reached".into());
        }
        None
    }

    fn announce(self: &Arc<Self>, torrent: &Arc<SeedTorrent>, event: TrackerEvent) {
        let mut trackers = torrent.meta.trackers.clone();
        trackers.extend(torrent.request.trackers.iter().cloned());
        trackers.sort();
        trackers.dedup();
        if trackers.is_empty() {
            return;
        }
        let manager = Arc::clone(self);
        let torrent = Arc::clone(torrent);
        thread::spawn(move || {
            for tracker_url in &trackers {
                let request = AnnounceRequest {
                    tracker_url,
                    info_hash: &torrent.meta.info_hash,
                    peer_id: &torrent.peer_id,
                    port: manager.listen_addr().port(),
                    downloaded: torrent.meta.total_length,
                    left: 0,
                    uploaded: torrent.uploaded.load(Ordering::SeqCst),
                    event,
                    max_peers: torrent.request.config.max_peers,
                };
                if let Ok(response) = tracker::announce(
                    &request,
                    &TransportProfile::Direct,
                    &SystemTunnelProbe,
                    Duration::from_secs(10),
                ) && event != TrackerEvent::Stopped
                    && torrent.request.config.dial_tracker_peers
                    && torrent.state() == SeedState::Running
                {
                    for peer_addr in response.peers {
                        if torrent.peers_connected() >= torrent.request.config.max_peers {
                            break;
                        }
                        let manager = Arc::clone(&manager);
                        let torrent = Arc::clone(&torrent);
                        thread::spawn(move || manager.dial_peer(torrent, peer_addr));
                    }
                }
            }
        });
    }

    fn dial_peer(self: Arc<Self>, torrent: Arc<SeedTorrent>, addr: SocketAddr) {
        if torrent.state() != SeedState::Running {
            return;
        }
        let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_secs(5)) else {
            return;
        };
        let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
        let _ = stream.set_write_timeout(Some(Duration::from_secs(10)));
        if peer::write_handshake(&mut stream, &torrent.meta.info_hash, &torrent.peer_id).is_err() {
            return;
        }
        let Ok((info_hash, peer_id)) = peer::read_handshake(&mut stream) else {
            return;
        };
        if info_hash != torrent.meta.info_hash {
            return;
        }
        self.serve_session(torrent, stream, peer_id);
    }

    fn serve_inbound(self: Arc<Self>, mut stream: TcpStream) {
        let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
        let _ = stream.set_write_timeout(Some(Duration::from_secs(10)));
        let Ok((info_hash, peer_id)) = peer::read_handshake(&mut stream) else {
            return;
        };
        let torrent = {
            let torrents = self.torrents.lock().unwrap_or_else(|p| p.into_inner());
            torrents
                .get(&hex::encode(&info_hash))
                .filter(|torrent| torrent.state() == SeedState::Running)
                .cloned()
        };
        let Some(torrent) = torrent else {
            return;
        };
        if peer::write_handshake(&mut stream, &torrent.meta.info_hash, &torrent.peer_id).is_err() {
            return;
        }
        self.serve_session(torrent, stream, peer_id);
    }

    fn serve_session(
        self: &Arc<Self>,
        torrent: Arc<SeedTorrent>,
        stream: TcpStream,
        peer_id: [u8; 20],
    ) {
        if torrent.state() != SeedState::Running
            || torrent.peers_connected() >= torrent.request.config.max_peers
            || peer_id == torrent.peer_id
        {
            return;
        }
        {
            let peers = torrent.peers.lock().unwrap_or_else(|p| p.into_inner());
            if peers.values().any(|peer| peer.peer_id == peer_id) {
                return; // duplicate connection to the same peer
            }
        }
        let Ok(writer) = stream.try_clone() else {
            return;
        };
        let peer = Arc::new(PeerState {
            id: torrent.next_peer.fetch_add(1, Ordering::SeqCst),
            peer_id,
            interested: AtomicBool::new(false),
            choked: AtomicBool::new(true),
            served_window: AtomicU64::new(0),
            writer: Mutex::new(writer),
            limiter: RateLimiter::new(torrent.request.config.per_peer_upload_bps),
        });
        torrent
            .peers
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .insert(peer.id, Arc::clone(&peer));
        torrent
            .peers_peak
            .fetch_max(torrent.peers_connected(), Ordering::SeqCst);
        let _ = send_frame(&peer, 5, &bitfield(torrent.meta.piece_count()));
        let ext_handshake = bencode::dict([
            (
                b"m".to_vec(),
                bencode::dict([(
                    b"ut_metadata".to_vec(),
                    bencode::int(i64::from(OUR_UT_METADATA_ID)),
                )]),
            ),
            (
                b"metadata_size".to_vec(),
                bencode::int(torrent.meta.info_bytes.len() as i64),
            ),
        ]);
        let _ = send_extended(&peer, 0, &bencode::encoded(&ext_handshake));
        self.session_loop(&torrent, &peer, stream);
        torrent
            .peers
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .remove(&peer.id);
    }

    fn session_loop(
        self: &Arc<Self>,
        torrent: &Arc<SeedTorrent>,
        peer: &Arc<PeerState>,
        mut stream: TcpStream,
    ) {
        let _ = stream.set_read_timeout(Some(Duration::from_secs(30)));
        let mut peer_ext_id: u8 = 1;
        let mut last_send = Instant::now();
        while torrent.state() == SeedState::Running {
            let message = match peer::read_message_from(&mut stream) {
                Ok(message) => message,
                Err(Error::Io(error))
                    if matches!(
                        error.kind(),
                        std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut
                    ) =>
                {
                    if last_send.elapsed() >= Duration::from_secs(60) {
                        let _ = send_keepalive(peer);
                        last_send = Instant::now();
                    }
                    continue;
                }
                Err(_) => break,
            };
            match message {
                Message::Interested => {
                    peer.interested.store(true, Ordering::SeqCst);
                    rechoke(torrent, false);
                }
                Message::NotInterested => peer.interested.store(false, Ordering::SeqCst),
                Message::Request {
                    index,
                    begin,
                    length,
                } => {
                    if !self.serve_block(torrent, peer, index, begin, length) {
                        break;
                    }
                    last_send = Instant::now();
                }
                Message::Extended(id, payload) => {
                    if id == 0 {
                        if let Ok(parsed) = bencode::parse(&payload)
                            && let Some(map) = parsed.get(b"m")
                            && let Some(value) =
                                map.get(b"ut_metadata").and_then(bencode::Spanned::as_int)
                            && let Ok(value) = u8::try_from(value)
                            && value != 0
                        {
                            peer_ext_id = value;
                        }
                    } else if id == OUR_UT_METADATA_ID {
                        serve_metadata(torrent, peer, peer_ext_id, &payload);
                        last_send = Instant::now();
                    }
                }
                Message::Cancel {
                    index,
                    begin,
                    length,
                } => {
                    // Blocks are served synchronously in request order, so
                    // a cancel can only name a block already sent or not
                    // yet requested; both are safe to drop.
                    let _ = (index, begin, length);
                }
                Message::KeepAlive
                | Message::Choke
                | Message::Unchoke
                | Message::Have(_)
                | Message::Bitfield(_)
                | Message::Port
                | Message::Piece { .. }
                | Message::Unknown => {}
            }
        }
    }

    /// Serve one requested block under aggregate + per-torrent + per-peer
    /// caps. Returns false when the session must end.
    fn serve_block(
        self: &Arc<Self>,
        torrent: &Arc<SeedTorrent>,
        peer: &Arc<PeerState>,
        index: u32,
        begin: u32,
        length: u32,
    ) -> bool {
        let (index, begin, length) = (index as usize, begin as usize, length as usize);
        if peer.choked.load(Ordering::SeqCst)
            || !peer.interested.load(Ordering::SeqCst)
            || length == 0
            || length > MAX_BLOCK
            || index >= torrent.meta.piece_count()
            || begin + length > torrent.meta.piece_size(index)
        {
            torrent.rejected.fetch_add(1, Ordering::SeqCst);
            return true;
        }
        if torrent.uploaded.load(Ordering::SeqCst) + length as u64
            > torrent.request.config.max_uploaded_bytes
        {
            self.pause_torrent(torrent, "review_required: upload budget reached");
            return false;
        }
        let stop = || torrent.state() != SeedState::Running;
        let aggregate = self.aggregate_limiter(&torrent.request.config);
        if !aggregate.acquire(length, &stop)
            || !torrent.limiter.acquire(length, &stop)
            || !peer.limiter.acquire(length, &stop)
        {
            return false;
        }
        let Ok(block) = torrent.source.read_block(index, begin, length) else {
            torrent.rejected.fetch_add(1, Ordering::SeqCst);
            return true;
        };
        let mut payload = Vec::with_capacity(8 + block.len());
        payload.extend_from_slice(&(index as u32).to_be_bytes());
        payload.extend_from_slice(&(begin as u32).to_be_bytes());
        payload.extend_from_slice(&block);
        if send_frame(peer, 7, &payload).is_err() {
            return false;
        }
        torrent.uploaded.fetch_add(length as u64, Ordering::SeqCst);
        peer.served_window
            .fetch_add(length as u64, Ordering::SeqCst);
        self.metrics
            .record_upload(length as u64, EgressProfile::ClearnetExplicit);
        true
    }
}

fn serve_metadata(torrent: &SeedTorrent, peer: &PeerState, peer_ext_id: u8, payload: &[u8]) {
    let Ok(header) = bencode::parse(payload) else {
        return;
    };
    let msg_type = header
        .get(b"msg_type")
        .and_then(bencode::Spanned::as_int)
        .unwrap_or(-1);
    let piece = header
        .get(b"piece")
        .and_then(bencode::Spanned::as_int)
        .unwrap_or(-1);
    if msg_type != 0 || piece < 0 {
        return;
    }
    let info = &torrent.meta.info_bytes;
    let offset = piece as usize * METADATA_PIECE;
    if offset >= info.len() {
        let reject = bencode::dict([
            (b"msg_type".to_vec(), bencode::int(2)),
            (b"piece".to_vec(), bencode::int(piece)),
        ]);
        let _ = send_extended(peer, peer_ext_id, &bencode::encoded(&reject));
        return;
    }
    let end = (offset + METADATA_PIECE).min(info.len());
    let header = bencode::dict([
        (b"msg_type".to_vec(), bencode::int(1)),
        (b"piece".to_vec(), bencode::int(piece)),
        (b"total_size".to_vec(), bencode::int(info.len() as i64)),
    ]);
    let mut body = bencode::encoded(&header);
    body.extend_from_slice(&info[offset..end]);
    let _ = send_extended(peer, peer_ext_id, &body);
}

/// Choking round: unchoke the interested peers served most in the last
/// window, plus one rotating optimistic unchoke. Seed-side simplification
/// of tit-for-tat (a pure seed has no download rate to reciprocate).
fn rechoke(torrent: &SeedTorrent, reset_window: bool) {
    let peers: Vec<Arc<PeerState>> = torrent
        .peers
        .lock()
        .unwrap_or_else(|p| p.into_inner())
        .values()
        .cloned()
        .collect();
    let mut interested: Vec<Arc<PeerState>> = peers
        .iter()
        .filter(|peer| peer.interested.load(Ordering::SeqCst))
        .cloned()
        .collect();
    interested.sort_by_key(|peer| std::cmp::Reverse(peer.served_window.load(Ordering::SeqCst)));
    let slots = torrent.request.config.max_unchoked;
    let regular = if slots > 1 { slots - 1 } else { 1 };
    let mut unchoke: Vec<u64> = interested
        .iter()
        .take(regular)
        .map(|peer| peer.id)
        .collect();
    if interested.len() > slots && slots > 1 {
        let rest = &interested[unchoke.len()..];
        let cursor = torrent.optimistic_cursor.fetch_add(1, Ordering::SeqCst);
        unchoke.push(rest[cursor % rest.len()].id);
    } else {
        unchoke = interested.iter().map(|peer| peer.id).collect();
    }
    for peer in &peers {
        let should_unchoke = unchoke.contains(&peer.id);
        let was_choked = peer.choked.swap(!should_unchoke, Ordering::SeqCst);
        if should_unchoke && was_choked {
            let _ = send_frame(peer, 1, &[]); // unchoke
        } else if !should_unchoke && !was_choked {
            let _ = send_frame(peer, 0, &[]); // choke
        }
        if reset_window {
            peer.served_window.store(0, Ordering::SeqCst);
        }
    }
}

fn bitfield(piece_count: usize) -> Vec<u8> {
    let mut bytes = vec![0xffu8; piece_count.div_ceil(8)];
    let spare = bytes.len() * 8 - piece_count;
    if spare > 0
        && let Some(last) = bytes.last_mut()
    {
        *last &= 0xffu8 << spare;
    }
    bytes
}

fn send_frame(peer: &PeerState, id: u8, payload: &[u8]) -> Result<(), Error> {
    let mut writer = peer.writer.lock().unwrap_or_else(|p| p.into_inner());
    peer::write_message(&mut writer, id, payload)
}

fn send_extended(peer: &PeerState, ext_id: u8, payload: &[u8]) -> Result<(), Error> {
    let mut body = Vec::with_capacity(payload.len() + 1);
    body.push(ext_id);
    body.extend_from_slice(payload);
    send_frame(peer, 20, &body)
}

fn send_keepalive(peer: &PeerState) -> Result<(), Error> {
    let mut writer = peer.writer.lock().unwrap_or_else(|p| p.into_inner());
    writer.write_all(&0u32.to_be_bytes())?;
    Ok(())
}

fn now_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as u64
}

#[cfg(test)]
mod tests {
    use super::*;

    fn request(license: &str, egress: &str) -> SeedRequest {
        SeedRequest {
            source_root: PathBuf::from("/tmp"),
            license: license.into(),
            egress: egress.into(),
            terms_gated: false,
            trackers: Vec::new(),
            config: SeedConfig::default(),
        }
    }

    #[test]
    fn policy_allowlist_and_egress_label_fail_closed() {
        assert!(request("MIT", "clearnet-explicit").validate().is_ok());
        assert!(
            request("Apache-2.0", "clearnet-explicit")
                .validate()
                .is_ok()
        );
        assert!(request("GPL-3.0", "clearnet-explicit").validate().is_err());
        assert!(request("unknown", "clearnet-explicit").validate().is_err());
        assert!(request("MIT", "direct").validate().is_err());
        let mut gated = request("MIT", "clearnet-explicit");
        gated.terms_gated = true;
        assert!(gated.validate().is_err());
    }

    #[test]
    fn caps_are_maxima() {
        let config = SeedConfig {
            aggregate_upload_bps: AGGREGATE_UPLOAD_BPS + 1,
            ..SeedConfig::default()
        };
        assert!(config.validate().is_err());
        let config = SeedConfig {
            max_peers: MAX_SEED_PEERS + 1,
            ..SeedConfig::default()
        };
        assert!(config.validate().is_err());
        assert!(SeedConfig::default().validate().is_ok());
    }

    #[test]
    fn rate_limiter_bounds_throughput() {
        let limiter = RateLimiter::new(100_000);
        let started = Instant::now();
        // Burst is 25_000; serving 100_000 must take at least ~0.75s.
        for _ in 0..10 {
            assert!(limiter.acquire(10_000, &|| false));
        }
        assert!(
            started.elapsed() >= Duration::from_millis(600),
            "{:?}",
            started.elapsed()
        );
        assert!(!limiter.acquire(10_000, &|| true));
    }

    #[test]
    fn bitfield_spare_bits_are_zero() {
        assert_eq!(bitfield(10), vec![0xff, 0xc0]);
        assert_eq!(bitfield(8), vec![0xff]);
        assert_eq!(bitfield(1), vec![0x80]);
    }
}
