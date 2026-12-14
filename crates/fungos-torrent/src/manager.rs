//! Bounded acquisition manager: typed sources go in, verified VFS entries come
//! out. Downloads run on worker threads with a hard active-job cap. Pause,
//! resume and cancel are flags observed between blocks, and every verified piece
//! is journaled before the next request.

use std::{
    collections::BTreeMap,
    fs::{self, File, OpenOptions},
    io::{Read, Seek, SeekFrom, Write},
    net::SocketAddr,
    path::{Path, PathBuf},
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    thread,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use fungos_content::ContentId;
use serde::{Deserialize, Serialize};

use crate::{
    Error, hex,
    metainfo::{Magnet, TorrentMeta},
    peer::Peer,
    registrar::{ContentRegistrar, RegisterOutcome, UnavailableRegistrar},
    transport::{SystemTunnelProbe, TransportProfile, TunnelProbe},
    types::{
        AcquisitionOptions, AcquisitionPhase, AcquisitionStatus, SourceKind, SourceProvenance,
        SourceSpec,
    },
};

const PARTIAL_VERSION: u32 = 1;

#[derive(Clone)]
pub struct ManagerConfig {
    pub max_active: usize,
    pub staging_root: PathBuf,
    pub transport: TransportProfile,
    pub tunnel_probe: Arc<dyn TunnelProbe>,
    pub registrar: Arc<dyn ContentRegistrar>,
    pub connect_timeout: Duration,
    pub io_timeout: Duration,
    pub metadata_limit: usize,
}

impl ManagerConfig {
    pub fn new(staging_root: impl Into<PathBuf>) -> Self {
        Self {
            max_active: 2,
            staging_root: staging_root.into(),
            transport: TransportProfile::Direct,
            tunnel_probe: Arc::new(SystemTunnelProbe),
            registrar: Arc::new(UnavailableRegistrar),
            connect_timeout: Duration::from_secs(5),
            io_timeout: Duration::from_secs(10),
            metadata_limit: 4 * 1024 * 1024,
        }
    }

    pub fn with_transport(mut self, transport: TransportProfile) -> Self {
        self.transport = transport;
        self
    }

    pub fn with_tunnel_probe(mut self, probe: Arc<dyn TunnelProbe>) -> Self {
        self.tunnel_probe = probe;
        self
    }

    pub fn with_registrar(mut self, registrar: Arc<dyn ContentRegistrar>) -> Self {
        self.registrar = registrar;
        self
    }
}

pub struct AcquisitionManager {
    config: ManagerConfig,
    jobs: Mutex<BTreeMap<String, Arc<Job>>>,
    active: Arc<AtomicUsize>,
}

struct Job {
    id: String,
    spec: SourceSpec,
    options: AcquisitionOptions,
    status: Mutex<AcquisitionStatus>,
    pause: AtomicBool,
    cancel: AtomicBool,
    running: AtomicBool,
}

#[derive(Serialize, Deserialize)]
struct PartialState {
    version: u32,
    info_hash: String,
    total_length: u64,
    piece_length: u32,
    have: Vec<bool>,
    downloaded_bytes: u64,
    source: SourceProvenance,
}

struct Staging {
    file: File,
    state_path: PathBuf,
    provenance_path: PathBuf,
    state: PartialState,
}

impl AcquisitionManager {
    pub fn new(config: ManagerConfig) -> Self {
        Self {
            config,
            jobs: Mutex::new(BTreeMap::new()),
            active: Arc::new(AtomicUsize::new(0)),
        }
    }

    pub fn config(&self) -> &ManagerConfig {
        &self.config
    }

    pub fn add_torrent(
        &self,
        bytes: impl AsRef<[u8]>,
        mut options: AcquisitionOptions,
    ) -> Result<String, Error> {
        let meta = Arc::new(TorrentMeta::parse(bytes.as_ref())?);
        if options.trackers.is_empty() {
            options.trackers = meta.trackers.clone();
        }
        let spec = SourceSpec::Torrent { meta };
        self.insert(spec, options)
    }

    pub fn add_magnet(&self, uri: &str, mut options: AcquisitionOptions) -> Result<String, Error> {
        let magnet = Magnet::parse(uri)?;
        if options.trackers.is_empty() {
            options.trackers = magnet.trackers.clone();
        }
        let spec = SourceSpec::Magnet { magnet };
        self.insert(spec, options)
    }

    fn insert(&self, spec: SourceSpec, options: AcquisitionOptions) -> Result<String, Error> {
        let id = hex::encode(&spec.info_hash());
        let mut jobs = self
            .jobs
            .lock()
            .map_err(|_| Error::Internal("job table poisoned".into()))?;
        if jobs.contains_key(&id) {
            return Err(Error::AlreadyExists(id));
        }
        let provenance = provenance_for(&spec, &options);
        let status = AcquisitionStatus {
            id: id.clone(),
            phase: AcquisitionPhase::Queued,
            info_hash: id.clone(),
            name: spec.name().unwrap_or_else(|| id.clone()),
            content_id: options.expected_content_id.clone(),
            vfs_path: None,
            total_bytes: match &spec {
                SourceSpec::Torrent { meta } => meta.total_length,
                SourceSpec::Magnet { .. } => 0,
            },
            downloaded_bytes: 0,
            verified_pieces: 0,
            piece_count: match &spec {
                SourceSpec::Torrent { meta } => meta.piece_count(),
                SourceSpec::Magnet { .. } => 0,
            },
            peers_connected: 0,
            detail: None,
            updated_at_ms: now_ms(),
            provenance,
        };
        let job = Arc::new(Job {
            id: id.clone(),
            spec,
            options,
            status: Mutex::new(status),
            pause: AtomicBool::new(false),
            cancel: AtomicBool::new(false),
            running: AtomicBool::new(false),
        });
        jobs.insert(id.clone(), job);
        Ok(id)
    }

    pub fn status(&self, id: &str) -> Result<AcquisitionStatus, Error> {
        let job = self.job(id)?;
        job.status
            .lock()
            .map(|status| status.clone())
            .map_err(|_| Error::Internal("job status poisoned".into()))
    }

    pub fn list(&self) -> Result<Vec<AcquisitionStatus>, Error> {
        let jobs = self
            .jobs
            .lock()
            .map_err(|_| Error::Internal("job table poisoned".into()))?;
        let mut statuses = Vec::new();
        for job in jobs.values() {
            statuses.push(
                job.status
                    .lock()
                    .map_err(|_| Error::Internal("job status poisoned".into()))?
                    .clone(),
            );
        }
        Ok(statuses)
    }

    /// Start up to the configured number of queued jobs.
    pub fn start_pending(&self) -> Result<usize, Error> {
        let ids: Vec<String> = {
            let jobs = self
                .jobs
                .lock()
                .map_err(|_| Error::Internal("job table poisoned".into()))?;
            jobs.values()
                .filter(|job| {
                    job.status
                        .lock()
                        .map(|status| status.phase == AcquisitionPhase::Queued)
                        .unwrap_or(false)
                        && !job.running.load(Ordering::SeqCst)
                })
                .map(|job| job.id.clone())
                .collect()
        };
        let mut started = 0;
        for id in ids {
            if self.active.load(Ordering::SeqCst) >= self.config.max_active {
                break;
            }
            if self.start(&id).is_ok() {
                started += 1;
            }
        }
        Ok(started)
    }

    pub fn start(&self, id: &str) -> Result<(), Error> {
        let job = self.job(id)?;
        if job.cancel.load(Ordering::SeqCst) {
            return Err(Error::Cancelled);
        }
        {
            let status = job
                .status
                .lock()
                .map_err(|_| Error::Internal("job status poisoned".into()))?;
            if matches!(
                status.phase,
                AcquisitionPhase::Complete | AcquisitionPhase::Cancelled
            ) {
                return Err(Error::InvalidState(format!(
                    "cannot start job in {:?}",
                    status.phase
                )));
            }
        }
        if job.running.swap(true, Ordering::SeqCst) {
            return Ok(());
        }
        if self
            .active
            .fetch_update(Ordering::SeqCst, Ordering::SeqCst, |active| {
                (active < self.config.max_active).then_some(active + 1)
            })
            .is_err()
        {
            job.running.store(false, Ordering::SeqCst);
            return Err(Error::Capacity {
                max_active: self.config.max_active,
            });
        }
        set_phase(job.as_ref(), AcquisitionPhase::Queued, None);
        let job_for_thread = Arc::clone(&job);
        let config = self.config.clone();
        let active = Arc::clone(&self.active);
        thread::Builder::new()
            .name(format!("fungos-torrent-{id}"))
            .spawn(move || {
                let _guard = ActiveGuard(active);
                let result = run_job(&job_for_thread, &config);
                finish_job(&job_for_thread, result);
                job_for_thread.running.store(false, Ordering::SeqCst);
            })
            .map_err(|error| {
                job.running.store(false, Ordering::SeqCst);
                self.active.fetch_sub(1, Ordering::SeqCst);
                Error::Internal(format!("spawn worker: {error}"))
            })?;
        Ok(())
    }

    pub fn pause(&self, id: &str) -> Result<(), Error> {
        let job = self.job(id)?;
        {
            let status = job
                .status
                .lock()
                .map_err(|_| Error::Internal("job status poisoned".into()))?;
            if status.phase.is_terminal() {
                return Err(Error::InvalidState(format!(
                    "cannot pause job in {:?}",
                    status.phase
                )));
            }
        }
        job.pause.store(true, Ordering::SeqCst);
        if !job.running.load(Ordering::SeqCst) {
            set_phase(job.as_ref(), AcquisitionPhase::Paused, None);
        }
        Ok(())
    }

    pub fn resume(&self, id: &str) -> Result<(), Error> {
        let job = self.job(id)?;
        {
            let mut status = job
                .status
                .lock()
                .map_err(|_| Error::Internal("job status poisoned".into()))?;
            if status.phase != AcquisitionPhase::Paused {
                return Err(Error::InvalidState(format!(
                    "cannot resume job in {:?}",
                    status.phase
                )));
            }
            status.phase = AcquisitionPhase::Queued;
            status.detail = None;
            status.updated_at_ms = now_ms();
        }
        job.pause.store(false, Ordering::SeqCst);
        job.cancel.store(false, Ordering::SeqCst);
        self.start(id)
    }

    pub fn cancel(&self, id: &str) -> Result<(), Error> {
        let job = self.job(id)?;
        {
            let status = job
                .status
                .lock()
                .map_err(|_| Error::Internal("job status poisoned".into()))?;
            if status.phase.is_terminal() {
                return Err(Error::InvalidState(format!(
                    "cannot cancel job in {:?}",
                    status.phase
                )));
            }
        }
        job.cancel.store(true, Ordering::SeqCst);
        if !job.running.load(Ordering::SeqCst) {
            let staging = self.staging_paths(&job);
            let _ = cleanup_staging(&staging);
            set_phase(job.as_ref(), AcquisitionPhase::Cancelled, None);
        }
        Ok(())
    }

    pub fn wait(&self, id: &str, timeout: Duration) -> Result<AcquisitionStatus, Error> {
        let deadline = Instant::now() + timeout;
        loop {
            let status = self.status(id)?;
            let running = self.job(id)?.running.load(Ordering::SeqCst);
            if !running && (status.phase.is_terminal() || status.phase == AcquisitionPhase::Paused)
            {
                return Ok(status);
            }
            if Instant::now() >= deadline {
                return Err(Error::Timeout(format!("job {id} did not settle")));
            }
            thread::sleep(Duration::from_millis(10));
        }
    }

    fn job(&self, id: &str) -> Result<Arc<Job>, Error> {
        self.jobs
            .lock()
            .map_err(|_| Error::Internal("job table poisoned".into()))?
            .get(id)
            .cloned()
            .ok_or_else(|| Error::NotFound(id.into()))
    }

    fn staging_paths(&self, job: &Job) -> StagingPaths {
        let dir = self.config.staging_root.join(&job.id);
        StagingPaths {
            file: dir.join(safe_file_name(job)),
            state: dir.join("state.json"),
            provenance: dir.join("provenance.json"),
            dir,
        }
    }
}

/// Decrement the manager's active count even if a worker panics.
struct ActiveGuard(Arc<AtomicUsize>);

impl Drop for ActiveGuard {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::SeqCst);
    }
}

struct StagingPaths {
    dir: PathBuf,
    file: PathBuf,
    state: PathBuf,
    provenance: PathBuf,
}

fn cleanup_staging(paths: &StagingPaths) -> std::io::Result<()> {
    let _ = fs::remove_file(&paths.file);
    let _ = fs::remove_file(&paths.state);
    if paths.dir.is_dir() && fs::read_dir(&paths.dir)?.next().is_none() {
        fs::remove_dir(&paths.dir)?;
    }
    Ok(())
}

fn provenance_for(spec: &SourceSpec, options: &AcquisitionOptions) -> SourceProvenance {
    let (source_kind, name, trackers, magnet_peers) = match spec {
        SourceSpec::Torrent { meta } => (
            SourceKind::TorrentFile,
            Some(meta.name.clone()),
            meta.trackers.clone(),
            Vec::new(),
        ),
        SourceSpec::Magnet { magnet } => (
            SourceKind::Magnet,
            magnet.display_name.clone(),
            magnet.trackers.clone(),
            magnet.peers.clone(),
        ),
    };
    let mut trackers = trackers;
    trackers.extend(options.trackers.iter().cloned());
    trackers.sort();
    trackers.dedup();
    let mut peers: Vec<SocketAddr> = magnet_peers;
    peers.extend(options.peers.iter().copied());
    peers.sort();
    peers.dedup();
    SourceProvenance {
        source_kind,
        info_hash: hex::encode(&spec.info_hash()),
        display_name: name,
        trackers,
        peers: peers.into_iter().map(|peer| peer.to_string()).collect(),
        license: options.license.clone(),
        durability: options.durability,
        independent_sources: options.independent_sources,
        seeders: options.seeders,
        source_health: options.source_health.clone(),
        content_id: options.expected_content_id.clone(),
        vfs_path: None,
        partial_state: None,
        observed_at_ms: now_ms(),
    }
}

fn safe_file_name(job: &Job) -> String {
    let name = match &job.spec {
        SourceSpec::Torrent { meta } => meta.file_name.clone(),
        SourceSpec::Magnet { magnet } => magnet
            .display_name
            .clone()
            .unwrap_or_else(|| format!("{}.bin", &job.id[..16])),
    };
    let cleaned: String = name
        .chars()
        .map(|character| {
            if character.is_ascii_alphanumeric() || matches!(character, '.' | '-' | '_') {
                character
            } else {
                '_'
            }
        })
        .collect();
    if cleaned.is_empty() || cleaned == "." || cleaned == ".." {
        "payload.bin".into()
    } else {
        cleaned
    }
}

fn run_job(job: &Job, config: &ManagerConfig) -> Result<(), Error> {
    // A protected profile is checked before metadata, staging or any peer
    // socket. A tunnel that is absent at start never creates a staging file.
    if let TransportProfile::Protected(protected) = &config.transport {
        config.tunnel_probe.verify(protected)?;
    }
    let mut meta = match &job.spec {
        SourceSpec::Torrent { meta } => (**meta).clone(),
        SourceSpec::Magnet { magnet } => {
            set_phase(job, AcquisitionPhase::FetchingMetadata, None);
            let peers = peers_for(job);
            if peers.is_empty() {
                return Err(Error::NoPeers(
                    "magnet has no explicit peers; tracker announce is not part of this slice"
                        .into(),
                ));
            }
            let metadata = fetch_metadata(job, config, &peers, &magnet.info_hash)?;
            check_control(job)?;
            TorrentMeta::from_info(
                metadata,
                magnet.info_hash,
                magnet.trackers.clone(),
                magnet.display_name.clone(),
            )?
        }
    };
    // Keep the caller's trackers in provenance even when a magnet or torrent
    // supplied its own list.
    meta.trackers.extend(job.options.trackers.iter().cloned());
    meta.trackers.sort();
    meta.trackers.dedup();
    let paths = StagingPaths {
        dir: config.staging_root.join(&job.id),
        file: config.staging_root.join(&job.id).join(safe_file_name(job)),
        state: config.staging_root.join(&job.id).join("state.json"),
        provenance: config.staging_root.join(&job.id).join("provenance.json"),
    };
    fs::create_dir_all(&paths.dir)?;
    // Record the staging location before opening it so a cancel racing with
    // state initialization still has a directory to remove.
    update_status(job, |status| {
        status.provenance.partial_state = Some(paths.state.clone());
    });
    let mut staging = Staging::open(&paths, &meta, provenance_for(&job.spec, &job.options))?;
    update_status(job, |status| {
        status.total_bytes = meta.total_length;
        status.piece_count = meta.piece_count();
        status.downloaded_bytes = staging.state.downloaded_bytes;
        status.verified_pieces = staging.state.have.iter().filter(|have| **have).count();
        status.provenance.partial_state = Some(paths.state.clone());
        status.provenance.trackers = meta.trackers.clone();
        status.phase = AcquisitionPhase::Downloading;
        status.detail = Some("downloading verified pieces".into());
    });
    write_json(&paths.provenance, &staging.state.source)?;

    let peers = peers_for(job);
    if peers.is_empty() {
        return Err(Error::NoPeers(
            "no peers supplied; this slice uses explicit/local peers".into(),
        ));
    }
    let mut pool = PeerPool::connect(
        &peers,
        &meta.info_hash,
        meta.piece_count(),
        config,
        job.options.max_peers.max(1),
    )?;
    update_status(job, |status| {
        status.peers_connected = pool.len();
    });

    for index in 0..meta.piece_count() {
        check_control(job)?;
        // Re-check protected egress between pieces. A tunnel that disappears
        // stops the next request instead of letting an existing socket carry
        // unprotected bytes to completion.
        ensure_transport(config)?;
        if staging.state.have[index] {
            continue;
        }
        let length = meta.piece_size(index);
        let mut last_error = None;
        for _ in 0..pool.len().max(1) {
            let Some(peer_index) = pool.find_peer(index) else {
                break;
            };
            let deadline = Instant::now() + config.io_timeout;
            let piece = match pool.fetch(peer_index, index, length, deadline) {
                Ok(piece) => piece,
                Err(error) => {
                    last_error = Some(error);
                    pool.drop_peer(peer_index);
                    continue;
                }
            };
            if !meta.verify_piece(index, &piece) {
                last_error = Some(Error::HashMismatch {
                    piece: index,
                    expected: hex::encode(&meta.pieces[index]),
                });
                pool.drop_peer(peer_index);
                continue;
            }
            staging.write_piece(index, &piece)?;
            check_control(job)?;
            update_status(job, |status| {
                status.downloaded_bytes = staging.state.downloaded_bytes;
                status.verified_pieces = staging.state.have.iter().filter(|have| **have).count();
                status.peers_connected = pool.len();
            });
            last_error = None;
            break;
        }
        if !staging.state.have[index] {
            return Err(last_error
                .unwrap_or_else(|| Error::NoPeers(format!("no peer has verified piece {index}"))));
        }
    }

    check_control(job)?;
    set_phase(job, AcquisitionPhase::Verifying, None);
    let actual = blake3_file(&paths.file)?;
    if let Some(expected) = &job.options.expected_content_id
        && &actual != expected
    {
        return Err(Error::ContentIdMismatch {
            expected: expected.to_string(),
            actual: actual.to_string(),
        });
    }
    let mut provenance = staging.state.source.clone();
    provenance.content_id = Some(actual.clone());
    provenance.vfs_path = Some(job.options.output_path.clone());
    provenance.partial_state = Some(paths.state.clone());
    let outcome = config.registrar.register(
        &job.options.output_path,
        &paths.file,
        &actual,
        &job.options.media_type,
        &provenance,
    )?;
    verify_registration(&outcome, &actual)?;
    provenance.vfs_path = Some(outcome.path.clone());
    provenance.partial_state = None;
    write_json(&paths.provenance, &provenance)?;
    let _ = fs::remove_file(&paths.state);
    let _ = fs::remove_file(&paths.file);
    update_status(job, |status| {
        status.phase = AcquisitionPhase::Complete;
        status.content_id = Some(actual.clone());
        status.vfs_path = Some(outcome.path.clone());
        status.downloaded_bytes = meta.total_length;
        status.verified_pieces = meta.piece_count();
        status.peers_connected = 0;
        status.provenance = provenance.clone();
        status.detail = Some("whole-file hash verified; VFS entry registered".into());
    });
    Ok(())
}

impl Staging {
    fn open(
        paths: &StagingPaths,
        meta: &TorrentMeta,
        source: SourceProvenance,
    ) -> Result<Self, Error> {
        fs::create_dir_all(&paths.dir)?;
        let mut state = if paths.state.is_file() {
            match serde_json::from_slice::<PartialState>(&fs::read(&paths.state)?) {
                Ok(state)
                    if state.version == PARTIAL_VERSION
                        && state.info_hash == meta.info_hash_hex()
                        && state.total_length == meta.total_length
                        && state.piece_length == meta.piece_length
                        && state.have.len() == meta.piece_count() =>
                {
                    state
                }
                _ => PartialState {
                    version: PARTIAL_VERSION,
                    info_hash: meta.info_hash_hex(),
                    total_length: meta.total_length,
                    piece_length: meta.piece_length,
                    have: vec![false; meta.piece_count()],
                    downloaded_bytes: 0,
                    source: source.clone(),
                },
            }
        } else {
            PartialState {
                version: PARTIAL_VERSION,
                info_hash: meta.info_hash_hex(),
                total_length: meta.total_length,
                piece_length: meta.piece_length,
                have: vec![false; meta.piece_count()],
                downloaded_bytes: 0,
                source: source.clone(),
            }
        };
        state.source = source;
        let mut file = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(&paths.file)?;
        if file.metadata()?.len() != meta.total_length {
            file.set_len(meta.total_length)?;
        }
        // A partial state is a claim, not proof: rehash each held piece before
        // trusting it, so a bit-rotted or truncated staging file is re-fetched.
        let mut downloaded = 0u64;
        for index in 0..meta.piece_count() {
            if !state.have[index] {
                continue;
            }
            let length = meta.piece_size(index);
            let mut bytes = vec![0u8; length];
            file.seek(SeekFrom::Start(index as u64 * u64::from(meta.piece_length)))?;
            if file.read_exact(&mut bytes).is_err() || !meta.verify_piece(index, &bytes) {
                state.have[index] = false;
            } else {
                downloaded += length as u64;
            }
        }
        state.downloaded_bytes = downloaded;
        let mut staging = Self {
            file,
            state_path: paths.state.clone(),
            provenance_path: paths.provenance.clone(),
            state,
        };
        staging.save()?;
        Ok(staging)
    }

    fn write_piece(&mut self, index: usize, bytes: &[u8]) -> Result<(), Error> {
        let length = self.state.partial_piece_length(index);
        if bytes.len() != length {
            return Err(Error::Internal(format!(
                "piece {index} is {} bytes, expected {length}",
                bytes.len()
            )));
        }
        self.file.seek(SeekFrom::Start(
            index as u64 * u64::from(self.state.piece_length),
        ))?;
        self.file.write_all(bytes)?;
        self.state.have[index] = true;
        self.state.downloaded_bytes += bytes.len() as u64;
        self.save()
    }

    fn save(&mut self) -> Result<(), Error> {
        write_json(&self.state_path, &self.state)?;
        write_json(&self.provenance_path, &self.state.source)?;
        Ok(())
    }
}

impl PartialState {
    fn partial_piece_length(&self, index: usize) -> usize {
        let offset = index as u64 * u64::from(self.piece_length);
        (self.total_length - offset).min(u64::from(self.piece_length)) as usize
    }
}

struct PeerPool {
    peers: Vec<Option<Peer>>,
}

impl PeerPool {
    fn connect(
        addresses: &[SocketAddr],
        info_hash: &[u8; 20],
        piece_count: usize,
        config: &ManagerConfig,
        max_peers: usize,
    ) -> Result<Self, Error> {
        let mut peers = Vec::new();
        let mut errors = Vec::new();
        for address in addresses.iter().take(max_peers) {
            match Peer::connect(
                *address,
                info_hash,
                &config.transport,
                config.tunnel_probe.as_ref(),
                config.connect_timeout,
            ) {
                Ok(mut peer) => {
                    let deadline = Instant::now() + config.io_timeout;
                    match peer.prepare(piece_count, deadline) {
                        Ok(()) => peers.push(Some(peer)),
                        Err(error) => errors.push(error.to_string()),
                    }
                }
                Err(error) => errors.push(error.to_string()),
            }
        }
        if peers.is_empty() {
            return Err(Error::NoPeers(if errors.is_empty() {
                "no peer addresses supplied".into()
            } else {
                errors.join("; ")
            }));
        }
        Ok(Self { peers })
    }

    fn len(&self) -> usize {
        self.peers.iter().filter(|peer| peer.is_some()).count()
    }

    fn find_peer(&self, index: usize) -> Option<usize> {
        self.peers.iter().enumerate().find_map(|(offset, peer)| {
            peer.as_ref()
                .filter(|peer| peer.has_piece(index))
                .map(|_| offset)
        })
    }

    fn fetch(
        &mut self,
        peer: usize,
        index: usize,
        length: usize,
        deadline: Instant,
    ) -> Result<Vec<u8>, Error> {
        self.peers[peer]
            .as_mut()
            .ok_or_else(|| Error::NoPeers("peer was dropped".into()))?
            .fetch_piece(index, length, deadline)
    }

    fn drop_peer(&mut self, index: usize) {
        self.peers[index] = None;
    }
}

fn fetch_metadata(
    job: &Job,
    config: &ManagerConfig,
    peers: &[SocketAddr],
    info_hash: &[u8; 20],
) -> Result<Vec<u8>, Error> {
    let mut errors = Vec::new();
    for address in peers.iter().take(job.options.max_peers.max(1)) {
        check_control(job)?;
        match Peer::connect(
            *address,
            info_hash,
            &config.transport,
            config.tunnel_probe.as_ref(),
            config.connect_timeout,
        ) {
            Ok(mut peer) => {
                let deadline = Instant::now() + config.io_timeout;
                match peer.fetch_metadata(config.metadata_limit, deadline) {
                    Ok(metadata) if peer.metadata_hash_matches(&metadata, info_hash) => {
                        return Ok(metadata);
                    }
                    Ok(_) => errors.push(format!("{address}: metadata does not match info hash")),
                    Err(error) => errors.push(format!("{address}: {error}")),
                }
            }
            Err(error) => errors.push(format!("{address}: {error}")),
        }
    }
    Err(Error::NoPeers(if errors.is_empty() {
        "no peers to fetch magnet metadata".into()
    } else {
        errors.join("; ")
    }))
}

fn peers_for(job: &Job) -> Vec<SocketAddr> {
    let mut peers = job.options.peers.clone();
    if let SourceSpec::Magnet { magnet } = &job.spec {
        peers.extend(magnet.peers.iter().copied());
    }
    peers.sort();
    peers.dedup();
    peers
}

fn ensure_transport(config: &ManagerConfig) -> Result<(), Error> {
    if let TransportProfile::Protected(protected) = &config.transport {
        config.tunnel_probe.verify(protected)?;
    }
    Ok(())
}

fn check_control(job: &Job) -> Result<(), Error> {
    if job.cancel.load(Ordering::SeqCst) {
        return Err(Error::Cancelled);
    }
    if job.pause.load(Ordering::SeqCst) {
        return Err(Error::Paused);
    }
    Ok(())
}

fn finish_job(job: &Job, result: Result<(), Error>) {
    match result {
        Ok(()) => {}
        Err(Error::Paused) => {
            let mut status = match job.status.lock() {
                Ok(status) => status,
                Err(_) => return,
            };
            status.phase = AcquisitionPhase::Paused;
            status.detail = Some("paused; verified pieces retained".into());
            status.updated_at_ms = now_ms();
        }
        Err(Error::Cancelled) => {
            let dir = job
                .status
                .lock()
                .ok()
                .and_then(|status| status.provenance.partial_state.clone())
                .and_then(|path| path.parent().map(Path::to_path_buf));
            if let Some(dir) = dir {
                let paths = StagingPaths {
                    file: dir.join("payload"),
                    dir: dir.clone(),
                    state: dir.join("state.json"),
                    provenance: dir.join("provenance.json"),
                };
                let _ = cleanup_staging(&paths);
                // The payload name is not necessarily `payload`; remove the
                // whole job directory only after the known files.
                let _ = fs::remove_dir_all(dir);
            }
            let mut status = match job.status.lock() {
                Ok(status) => status,
                Err(_) => return,
            };
            status.phase = AcquisitionPhase::Cancelled;
            status.detail = Some("cancelled; partial bytes removed".into());
            status.updated_at_ms = now_ms();
            status.provenance.partial_state = None;
        }
        Err(error) => {
            let mut status = match job.status.lock() {
                Ok(status) => status,
                Err(_) => return,
            };
            status.phase = AcquisitionPhase::Failed;
            status.detail = Some(error.to_string());
            status.updated_at_ms = now_ms();
        }
    }
}

fn set_phase(job: &Job, phase: AcquisitionPhase, detail: Option<String>) {
    if let Ok(mut status) = job.status.lock() {
        status.phase = phase;
        status.detail = detail;
        status.updated_at_ms = now_ms();
    }
}

fn update_status(job: &Job, update: impl FnOnce(&mut AcquisitionStatus)) {
    if let Ok(mut status) = job.status.lock() {
        update(&mut status);
        status.updated_at_ms = now_ms();
    }
}

fn verify_registration(outcome: &RegisterOutcome, expected: &ContentId) -> Result<(), Error> {
    if &outcome.content_id != expected {
        return Err(Error::Registration(format!(
            "registrar returned {} for {expected}",
            outcome.content_id
        )));
    }
    Ok(())
}

fn blake3_file(path: &Path) -> Result<ContentId, Error> {
    let mut file = File::open(path)?;
    let mut hasher = blake3::Hasher::new();
    let mut buffer = [0u8; 64 * 1024];
    loop {
        let read = file.read(&mut buffer)?;
        if read == 0 {
            break;
        }
        hasher.update(&buffer[..read]);
    }
    Ok(
        ContentId::parse(&format!("blake3:{}", hasher.finalize().to_hex()))
            .map_err(|error| Error::Internal(format!("blake3 content id: {error}")))?,
    )
}

fn write_json(path: &Path, value: &impl Serialize) -> Result<(), Error> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let temporary = path.with_extension(format!("tmp-{}", std::process::id()));
    fs::write(&temporary, serde_json::to_vec_pretty(value)?)?;
    fs::rename(temporary, path)?;
    Ok(())
}

fn now_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_millis() as u64)
        .unwrap_or(0)
}
