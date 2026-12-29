//! Bounded acquisition manager: typed sources go in, verified VFS entries come
//! out. Downloads run on worker threads with a hard active-job cap; inside a
//! job, one worker thread per connected peer claims pieces from a shared
//! scheduler (stream-window pieces in index order first, rarest-first
//! outside it, duplicate claims only in the endgame) and refills its slot
//! from untried peer addresses when a peer fails. Pause, resume and cancel
//! are flags observed between pieces, and every verified piece is journaled
//! before it is counted. Seeding is a separate explicit verb
//! (`seed_start`) under a labelled policy; see `seed.rs`.

use std::{
    collections::{BTreeMap, VecDeque},
    fs::{self, File, OpenOptions},
    io::{Read, Seek, SeekFrom, Write},
    net::SocketAddr,
    path::{Path, PathBuf},
    sync::{
        Arc, Mutex, MutexGuard,
        atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering},
    },
    thread,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use fungos_content::ContentId;
use serde::{Deserialize, Serialize};
use sha1::{Digest, Sha1};

use crate::{
    Error, hex,
    metainfo::{Magnet, TorrentMeta},
    metrics::{EgressProfile, Metrics},
    peer::Peer,
    registrar::{ContentRegistrar, RegisterOutcome, UnavailableRegistrar},
    seed::{SeedManager, SeedReceipt, SeedRequest},
    tracker::{self, AnnounceRequest, TrackerEvent},
    transport::{SystemTunnelProbe, TransportProfile, TunnelProbe},
    types::{
        AcquiredFile, AcquisitionOptions, AcquisitionPhase, AcquisitionStatus, SourceKind,
        SourceProvenance, SourceSpec, StreamWindow,
    },
    webseed::{self, WebSeedClient},
};

const PARTIAL_VERSION: u32 = 1;
const QUEUE_VERSION: u32 = 1;
static TEMP_COUNTER: AtomicU64 = AtomicU64::new(0);

#[derive(Clone)]
pub struct ManagerConfig {
    pub max_active: usize,
    pub staging_root: PathBuf,
    /// Durable queue metadata directory. One subdirectory per job retains the
    /// source, explicit options, and last status across process restarts.
    pub queue_root: PathBuf,
    pub transport: TransportProfile,
    pub tunnel_probe: Arc<dyn TunnelProbe>,
    pub registrar: Arc<dyn ContentRegistrar>,
    pub connect_timeout: Duration,
    pub io_timeout: Duration,
    pub metadata_limit: usize,
    /// Port advertised to trackers for downloads. Seeding listens on the
    /// seed config's listen address and advertises that port instead.
    pub announce_port: u16,
    /// Aggregate counters behind the `/metrics` exporter.
    pub metrics: Arc<Metrics>,
    /// Inference auto-pause hook for seeding: true while inference is busy.
    pub seed_inference_busy: Arc<dyn Fn() -> bool + Send + Sync>,
}

impl ManagerConfig {
    pub fn new(staging_root: impl Into<PathBuf>) -> Self {
        let staging_root = staging_root.into();
        Self {
            max_active: 2,
            queue_root: staging_root.join("queue"),
            staging_root,
            transport: TransportProfile::Direct,
            tunnel_probe: Arc::new(SystemTunnelProbe),
            registrar: Arc::new(UnavailableRegistrar),
            connect_timeout: Duration::from_secs(5),
            io_timeout: Duration::from_secs(10),
            metadata_limit: 4 * 1024 * 1024,
            announce_port: 6881,
            metrics: Metrics::new(),
            seed_inference_busy: Arc::new(|| false),
        }
    }

    pub fn with_transport(mut self, transport: TransportProfile) -> Self {
        self.transport = transport;
        self
    }

    pub fn with_queue_root(mut self, queue_root: impl Into<PathBuf>) -> Self {
        self.queue_root = queue_root.into();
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

    pub fn with_metrics(mut self, metrics: Arc<Metrics>) -> Self {
        self.metrics = metrics;
        self
    }

    pub fn with_seed_inference_busy(mut self, hook: Arc<dyn Fn() -> bool + Send + Sync>) -> Self {
        self.seed_inference_busy = hook;
        self
    }
}

/// Outcome of an explicit add. `deduped` means an existing non-failed job
/// was returned unchanged; `requeued` means a terminally `Failed` job was
/// merged with the new trackers/webseeds/peers and returned to `Queued`
/// (verified staging pieces are retained and rehashed on the next run).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AddOutcome {
    pub id: String,
    pub deduped: bool,
    pub requeued: bool,
}

pub struct AcquisitionManager {
    config: ManagerConfig,
    jobs: Mutex<BTreeMap<String, Arc<Job>>>,
    active: Arc<AtomicUsize>,
    seed: Arc<SeedManager>,
}

struct Job {
    id: String,
    spec: SourceSpec,
    options: AcquisitionOptions,
    peer_id: [u8; 20],
    queue_dir: PathBuf,
    status: Mutex<AcquisitionStatus>,
    seed_request: Mutex<Option<SeedRequest>>,
    pause: AtomicBool,
    cancel: AtomicBool,
    running: AtomicBool,
}

#[derive(Serialize, Deserialize)]
struct PersistedJob {
    version: u32,
    id: String,
    source_kind: String,
    source_value: String,
    options: AcquisitionOptions,
    status: AcquisitionStatus,
}

impl Job {
    fn persisted(&self) -> Result<PersistedJob, Error> {
        let (source_kind, source_value) = match &self.spec {
            SourceSpec::Torrent { .. } => ("torrent".to_owned(), "source.torrent".to_owned()),
            SourceSpec::Magnet { magnet } => ("magnet".to_owned(), magnet.uri.clone()),
        };
        let status = self
            .status
            .lock()
            .map_err(|_| Error::Internal("job status poisoned".into()))?
            .clone();
        Ok(PersistedJob {
            version: QUEUE_VERSION,
            id: self.id.clone(),
            source_kind,
            source_value,
            options: self.options.clone(),
            status,
        })
    }

    fn persist(&self) -> Result<(), Error> {
        let persisted = self.persisted()?;
        write_json(&self.queue_dir.join("job.json"), &persisted)
    }
}

#[derive(Serialize, Deserialize)]
struct PersistedSeed {
    request: SeedRequest,
    /// running | paused | stopped at last transition; a `running` record
    /// found at boot is what `resume_seeds` restarts after a crash.
    state: String,
    uploaded_bytes: u64,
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
        let seed = SeedManager::new(
            Arc::clone(&config.metrics),
            Arc::clone(&config.seed_inference_busy),
        );
        let manager = Self {
            config,
            jobs: Mutex::new(BTreeMap::new()),
            active: Arc::new(AtomicUsize::new(0)),
            seed,
        };
        manager.restore_persisted();
        manager
    }

    /// Restore durable queue entries. A job interrupted mid-flight returns to
    /// `Queued` so explicit `start_pending` can resume from its verified-piece
    /// journal; terminal and paused states stay as recorded.
    fn restore_persisted(&self) {
        let Ok(entries) = fs::read_dir(&self.config.queue_root) else {
            return;
        };
        let mut dirs: Vec<PathBuf> = entries
            .flatten()
            .filter(|entry| entry.path().is_dir())
            .map(|entry| entry.path())
            .collect();
        dirs.sort();
        for dir in dirs {
            let Ok(bytes) = fs::read(dir.join("job.json")) else {
                continue;
            };
            let Ok(persisted) = serde_json::from_slice::<PersistedJob>(&bytes) else {
                continue;
            };
            if persisted.version != QUEUE_VERSION {
                continue;
            }
            let source = match persisted.source_kind.as_str() {
                "magnet" => Magnet::parse(&persisted.source_value)
                    .map(|magnet| SourceSpec::Magnet { magnet }),
                "torrent" => fs::read(dir.join(&persisted.source_value))
                    .map_err(Error::Io)
                    .and_then(|info_bytes| {
                        let info_hash: [u8; 20] = Sha1::digest(&info_bytes).into();
                        TorrentMeta::from_info(
                            info_bytes,
                            info_hash,
                            persisted.status.provenance.trackers.clone(),
                            persisted.status.provenance.display_name.clone(),
                        )
                    })
                    .map(|mut meta| {
                        meta.webseeds = persisted.status.provenance.webseeds.clone();
                        SourceSpec::Torrent {
                            meta: Arc::new(meta),
                        }
                    }),
                _ => continue,
            };
            let Ok(spec) = source else {
                continue;
            };
            let mut status = persisted.status;
            let seed_record: Option<PersistedSeed> = fs::read(dir.join("seed.json"))
                .ok()
                .and_then(|bytes| serde_json::from_slice(&bytes).ok());
            if status.phase == AcquisitionPhase::Seeding {
                status.phase = AcquisitionPhase::SeedPaused;
                status.peers_connected = 0;
                status.detail =
                    Some("recovered after restart; seeding paused until resume_seeds".into());
                status.updated_at_ms = now_ms();
            }
            let recovered = matches!(
                status.phase,
                AcquisitionPhase::FetchingMetadata
                    | AcquisitionPhase::Downloading
                    | AcquisitionPhase::Verifying
            );
            if recovered {
                status.phase = AcquisitionPhase::Queued;
                status.detail = Some("recovered after restart; verified pieces retained".into());
                status.updated_at_ms = now_ms();
            }
            let job = Arc::new(Job {
                id: persisted.id.clone(),
                spec,
                options: persisted.options,
                peer_id: crate::peer::local_peer_id(),
                queue_dir: dir.clone(),
                status: Mutex::new(status),
                seed_request: Mutex::new(None),
                pause: AtomicBool::new(false),
                cancel: AtomicBool::new(false),
                running: AtomicBool::new(false),
            });
            if let Some(record) = seed_record
                && let Ok(mut slot) = job.seed_request.lock()
            {
                *slot = Some(record.request);
            }
            if let Ok(mut jobs) = self.jobs.lock() {
                if jobs.contains_key(&persisted.id) {
                    continue;
                }
                jobs.insert(persisted.id.clone(), Arc::clone(&job));
            }
            if recovered {
                let _ = job.persist();
            }
        }
    }

    pub fn config(&self) -> &ManagerConfig {
        &self.config
    }

    pub fn add_torrent(
        &self,
        bytes: impl AsRef<[u8]>,
        options: AcquisitionOptions,
    ) -> Result<String, Error> {
        // Compat: plain add keeps the AlreadyExists dedupe error;
        // outcome callers distinguish deduped vs requeued.
        let outcome = self.add_torrent_with_outcome(bytes, options)?;
        if outcome.deduped {
            Err(Error::AlreadyExists(outcome.id))
        } else {
            Ok(outcome.id)
        }
    }

    pub fn add_torrent_with_outcome(
        &self,
        bytes: impl AsRef<[u8]>,
        mut options: AcquisitionOptions,
    ) -> Result<AddOutcome, Error> {
        let meta = Arc::new(TorrentMeta::parse(bytes.as_ref())?);
        if options.trackers.is_empty() {
            options.trackers = meta.trackers.clone();
        }
        if options.webseeds.is_empty() {
            options.webseeds = meta.webseeds.clone();
        }
        let spec = SourceSpec::Torrent { meta };
        self.insert(spec, options)
    }

    pub fn add_magnet(&self, uri: &str, options: AcquisitionOptions) -> Result<String, Error> {
        let outcome = self.add_magnet_with_outcome(uri, options)?;
        if outcome.deduped {
            Err(Error::AlreadyExists(outcome.id))
        } else {
            Ok(outcome.id)
        }
    }

    pub fn add_magnet_with_outcome(
        &self,
        uri: &str,
        mut options: AcquisitionOptions,
    ) -> Result<AddOutcome, Error> {
        let magnet = Magnet::parse(uri)?;
        if options.trackers.is_empty() {
            options.trackers = magnet.trackers.clone();
        }
        if options.webseeds.is_empty() {
            options.webseeds = magnet.webseeds.clone();
        }
        let spec = SourceSpec::Magnet { magnet };
        self.insert(spec, options)
    }

    fn insert(&self, spec: SourceSpec, options: AcquisitionOptions) -> Result<AddOutcome, Error> {
        let id = hex::encode(&spec.info_hash());
        let mut jobs = self
            .jobs
            .lock()
            .map_err(|_| Error::Internal("job table poisoned".into()))?;
        if let Some(existing) = jobs.get(&id).cloned() {
            let phase = existing
                .status
                .lock()
                .map_err(|_| Error::Internal("job status poisoned".into()))?
                .phase;
            // Dedupe by infohash, except a terminally Failed job: a
            // transient peer/tracker failure must not brick the infohash
            // forever. Re-adding merges the new trackers/webseeds/peers
            // into the retained job (staging verified pieces stay on disk
            // and are rehashed before use) and requeues it. Complete,
            // Cancelled, Paused and in-flight jobs dedupe unchanged.
            if phase != AcquisitionPhase::Failed || existing.running.load(Ordering::SeqCst) {
                return Ok(AddOutcome {
                    id,
                    deduped: true,
                    requeued: false,
                });
            }
            let merged_options = merge_options(&existing.options, options);
            let merged_spec = merge_spec(&existing.spec, spec);
            let queue_dir = existing.queue_dir.clone();
            fs::create_dir_all(&queue_dir)?;
            if let SourceSpec::Torrent { meta } = &merged_spec {
                write_atomic(&queue_dir.join("source.torrent"), &meta.info_bytes)?;
            }
            let mut status = existing
                .status
                .lock()
                .map_err(|_| Error::Internal("job status poisoned".into()))?
                .clone();
            status.phase = AcquisitionPhase::Queued;
            status.peers_connected = 0;
            status.detail = Some(
                "requeued after failure; merged trackers/webseeds/peers, verified pieces retained"
                    .into(),
            );
            status.updated_at_ms = now_ms();
            if let SourceSpec::Torrent { meta } = &merged_spec {
                status.total_bytes = meta.total_length;
                status.piece_count = meta.piece_count();
                status.name = meta.name.clone();
            }
            status.provenance =
                provenance_for(&merged_spec, &merged_options, &self.config.transport);
            // Preserve the staging pointer so status keeps naming the
            // retained partial state until the next run reopens it.
            if status.provenance.partial_state.is_none() {
                status.provenance.partial_state =
                    Some(self.config.staging_root.join(&id).join("state.json"));
            }
            let job = Arc::new(Job {
                id: id.clone(),
                spec: merged_spec,
                options: merged_options,
                peer_id: crate::peer::local_peer_id(),
                queue_dir,
                status: Mutex::new(status),
                seed_request: Mutex::new(None),
                pause: AtomicBool::new(false),
                cancel: AtomicBool::new(false),
                running: AtomicBool::new(false),
            });
            job.persist()?;
            jobs.insert(id.clone(), job);
            return Ok(AddOutcome {
                id,
                deduped: false,
                requeued: true,
            });
        }
        let queue_dir = self.config.queue_root.join(&id);
        fs::create_dir_all(&queue_dir)?;
        if let SourceSpec::Torrent { meta } = &spec {
            write_atomic(&queue_dir.join("source.torrent"), &meta.info_bytes)?;
        }
        let provenance = provenance_for(&spec, &options, &self.config.transport);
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
            uploaded_bytes: 0,
            verified_pieces: 0,
            piece_count: match &spec {
                SourceSpec::Torrent { meta } => meta.piece_count(),
                SourceSpec::Magnet { .. } => 0,
            },
            peers_connected: 0,
            detail: None,
            updated_at_ms: now_ms(),
            provenance,
            files: Vec::new(),
        };
        let job = Arc::new(Job {
            id: id.clone(),
            spec,
            options,
            peer_id: crate::peer::local_peer_id(),
            queue_dir,
            status: Mutex::new(status),
            seed_request: Mutex::new(None),
            pause: AtomicBool::new(false),
            cancel: AtomicBool::new(false),
            running: AtomicBool::new(false),
        });
        job.persist()?;
        jobs.insert(id.clone(), job);
        Ok(AddOutcome {
            id,
            deduped: false,
            requeued: false,
        })
    }

    /// Look up an existing job by infohash (the job id) without adding it.
    pub fn find_by_infohash(&self, info_hash: &str) -> Option<AcquisitionStatus> {
        self.status(info_hash).ok()
    }

    pub fn status(&self, id: &str) -> Result<AcquisitionStatus, Error> {
        let job = self.job(id)?;
        self.sync_seed_status(&job);
        job.status
            .lock()
            .map(|status| status.clone())
            .map_err(|_| Error::Internal("job status poisoned".into()))
    }

    pub fn list(&self) -> Result<Vec<AcquisitionStatus>, Error> {
        self.sync_all_seed_statuses();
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
        let mut config = self.config.clone();
        if let Some(transport) = &job.options.transport {
            config.transport = transport.clone();
        }
        let active = Arc::clone(&self.active);
        thread::Builder::new()
            .name(format!("fungos-torrent-{id}"))
            .spawn(move || {
                let _guard = ActiveGuard(active);
                let result = run_job(&job_for_thread, &config);
                finish_job(&job_for_thread, &config, result);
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
        self.sync_seed_status(&job);
        if job
            .status
            .lock()
            .map(|status| status.phase == AcquisitionPhase::Seeding)
            .unwrap_or(false)
        {
            return self.seed_pause(id).map(|_| ());
        }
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
            job.persist()?;
        }
        Ok(())
    }

    pub fn resume(&self, id: &str) -> Result<(), Error> {
        let job = self.job(id)?;
        self.sync_seed_status(&job);
        if job
            .status
            .lock()
            .map(|status| status.phase == AcquisitionPhase::SeedPaused)
            .unwrap_or(false)
        {
            let request = job
                .seed_request
                .lock()
                .ok()
                .and_then(|slot| slot.clone())
                .ok_or_else(|| {
                    Error::InvalidState("seed_paused job has no stored seed request".into())
                })?;
            return self.seed_start(id, request).map(|_| ());
        }
        {
            let mut status = job
                .status
                .lock()
                .map_err(|_| Error::Internal("job status poisoned".into()))?;
            // Resume requeues Paused and terminally Failed jobs alike:
            // Failed is a transient outcome (peer/tracker timeout), not a
            // permanent verdict, and verified pieces are retained.
            if !matches!(
                status.phase,
                AcquisitionPhase::Paused | AcquisitionPhase::Failed
            ) {
                return Err(Error::InvalidState(format!(
                    "cannot resume job in {:?}",
                    status.phase
                )));
            }
            let was_failed = status.phase == AcquisitionPhase::Failed;
            status.phase = AcquisitionPhase::Queued;
            status.detail =
                was_failed.then(|| "requeued after failure; verified pieces retained".to_owned());
            status.updated_at_ms = now_ms();
        }
        job.pause.store(false, Ordering::SeqCst);
        job.cancel.store(false, Ordering::SeqCst);
        job.persist()?;
        match self.start(id) {
            Err(Error::Capacity { .. }) => Ok(()),
            other => other,
        }
    }

    pub fn cancel(&self, id: &str) -> Result<(), Error> {
        let job = self.job(id)?;
        self.sync_seed_status(&job);
        if job
            .status
            .lock()
            .map(|status| {
                matches!(
                    status.phase,
                    AcquisitionPhase::Seeding | AcquisitionPhase::SeedPaused
                )
            })
            .unwrap_or(false)
        {
            let _ = self.seed_stop(id);
            set_phase(&job, AcquisitionPhase::Cancelled, None);
            return job.persist();
        }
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
            job.persist()?;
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

    /// Start seeding a known torrent from a link-farm staging view under
    /// an explicit policy. The job must already hold metainfo (torrent
    /// add or completed download); magnet-only jobs refuse until metadata
    /// is fetched. Verification runs in the background (receipt state
    /// `verifying` -> `running`); peers are accepted only after it passes.
    pub fn seed_start(&self, id: &str, request: SeedRequest) -> Result<SeedReceipt, Error> {
        let job = self.job(id)?;
        let meta = match &job.spec {
            SourceSpec::Torrent { meta } => Arc::clone(meta),
            SourceSpec::Magnet { .. } => {
                return Err(Error::InvalidState(
                    "seed_start needs torrent metainfo; magnet-only job has none yet".into(),
                ));
            }
        };
        {
            let status = job
                .status
                .lock()
                .map_err(|_| Error::Internal("job status poisoned".into()))?;
            if job.running.load(Ordering::SeqCst)
                || matches!(
                    status.phase,
                    AcquisitionPhase::Downloading
                        | AcquisitionPhase::FetchingMetadata
                        | AcquisitionPhase::Verifying
                        | AcquisitionPhase::Queued
                )
            {
                return Err(Error::InvalidState(format!(
                    "cannot seed job in {:?}; download must complete first",
                    status.phase
                )));
            }
        }
        let uploaded_so_far = job
            .status
            .lock()
            .map(|status| status.uploaded_bytes)
            .unwrap_or(0);
        let receipt = self.seed.start(meta, request.clone(), uploaded_so_far)?;
        if let Ok(mut slot) = job.seed_request.lock() {
            *slot = Some(request);
        }
        self.persist_seed(&job, "running");
        update_status(&job, |status| {
            status.phase = AcquisitionPhase::Seeding;
            status.detail = Some(format!(
                "seeding {} egress={} license={} listen={}",
                receipt.state, receipt.egress, receipt.license, receipt.listen_addr
            ));
            status.provenance.license = Some(receipt.license.clone());
            status.provenance.transport_profile = receipt.egress.clone();
        });
        let _ = job.persist();
        Ok(receipt)
    }

    /// Register a held torrent (metainfo only, no download) and seed it.
    /// This is the Spark shape: bytes already on disk in a link-farm view,
    /// indexed and hash-verified, never re-downloaded or duplicated.
    pub fn seed_start_torrent(
        &self,
        bytes: impl AsRef<[u8]>,
        mut options: AcquisitionOptions,
        request: SeedRequest,
    ) -> Result<SeedReceipt, Error> {
        request.validate()?;
        let meta = Arc::new(TorrentMeta::parse(bytes.as_ref())?);
        if options.trackers.is_empty() {
            options.trackers = meta.trackers.clone();
        }
        options.license = Some(request.license.clone());
        let id = meta.info_hash_hex();
        let total = meta.total_length;
        let pieces = meta.piece_count();
        match self.insert(SourceSpec::Torrent { meta }, options) {
            Ok(_) => {}
            Err(error) => return Err(error),
        }
        let job = self.job(&id)?;
        {
            let status = job
                .status
                .lock()
                .map_err(|_| Error::Internal("job status poisoned".into()))?;
            if matches!(
                status.phase,
                AcquisitionPhase::Downloading
                    | AcquisitionPhase::FetchingMetadata
                    | AcquisitionPhase::Verifying
            ) || job.running.load(Ordering::SeqCst)
            {
                return Err(Error::InvalidState(format!(
                    "cannot seed job in {:?}; download in flight",
                    status.phase
                )));
            }
        }
        update_status(&job, |status| {
            if status.phase == AcquisitionPhase::Queued {
                status.phase = AcquisitionPhase::Complete;
                status.downloaded_bytes = total;
                status.verified_pieces = pieces;
                status.detail = Some("held torrent registered for seeding; no download".into());
            }
        });
        let _ = job.persist();
        self.seed_start(&id, request)
    }

    pub fn seed_pause(&self, id: &str) -> Result<SeedReceipt, Error> {
        let job = self.job(id)?;
        let receipt = self.seed.pause(id, "paused_by_operator")?;
        self.persist_seed(&job, "paused");
        update_status(&job, |status| {
            status.phase = AcquisitionPhase::SeedPaused;
            status.peers_connected = 0;
            status.uploaded_bytes = receipt.uploaded_bytes;
            status.detail = Some("seeding paused by operator; peers 0".into());
        });
        let _ = job.persist();
        Ok(receipt)
    }

    pub fn seed_stop(&self, id: &str) -> Result<SeedReceipt, Error> {
        let job = self.job(id)?;
        let receipt = self.seed.stop(id)?;
        self.persist_seed(&job, "stopped");
        update_status(&job, |status| {
            status.phase = AcquisitionPhase::Complete;
            status.peers_connected = 0;
            status.uploaded_bytes = receipt.uploaded_bytes;
            status.detail = Some(format!(
                "seeding stopped; uploaded {} bytes aggregate",
                receipt.uploaded_bytes
            ));
        });
        let _ = job.persist();
        Ok(receipt)
    }

    pub fn seed_receipt(&self, id: &str) -> Option<SeedReceipt> {
        self.seed.receipt(id)
    }

    pub fn any_seeding(&self) -> bool {
        self.seed.any_running()
    }

    /// Restart seeders that were running when the process died. Operator
    /// pauses/stops are persisted as such and are never auto-resumed.
    pub fn resume_seeds(&self) -> usize {
        let jobs: Vec<Arc<Job>> = self
            .jobs
            .lock()
            .map(|jobs| jobs.values().cloned().collect())
            .unwrap_or_default();
        let mut resumed = 0;
        for job in jobs {
            let record: Option<PersistedSeed> = fs::read(job.queue_dir.join("seed.json"))
                .ok()
                .and_then(|bytes| serde_json::from_slice(&bytes).ok());
            let Some(record) = record else { continue };
            if record.state != "running" {
                continue;
            }
            if self.seed_start(&job.id, record.request).is_ok() {
                resumed += 1;
            }
        }
        resumed
    }

    pub fn metrics(&self) -> Arc<Metrics> {
        Arc::clone(&self.config.metrics)
    }

    /// Prometheus exposition: exact bounded series, aggregate only.
    pub fn metrics_text(&self) -> String {
        let statuses = self.list().unwrap_or_default();
        let peers: usize = statuses.iter().map(|status| status.peers_connected).sum();
        let seeding = statuses
            .iter()
            .any(|status| status.phase == AcquisitionPhase::Seeding);
        let mut counts: Vec<(AcquisitionPhase, usize)> = Vec::new();
        for phase in AcquisitionPhase::all() {
            counts.push((
                phase,
                statuses
                    .iter()
                    .filter(|status| status.phase == phase)
                    .count(),
            ));
        }
        self.config.metrics.render(peers, seeding, &counts)
    }

    /// Checkpoint every live seed record (uploaded totals survive a crash
    /// to within one checkpoint interval).
    pub fn persist_seed_states(&self) {
        let jobs: Vec<Arc<Job>> = self
            .jobs
            .lock()
            .map(|jobs| jobs.values().cloned().collect())
            .unwrap_or_default();
        for job in jobs {
            if let Some(receipt) = self.seed.receipt(&job.id) {
                let state = match receipt.state.as_str() {
                    "running" | "verifying" => "running",
                    "paused" => "paused",
                    _ => "stopped",
                };
                self.persist_seed(&job, state);
                let _ = job.persist();
            }
        }
    }

    fn persist_seed(&self, job: &Job, state: &str) {
        let request = job.seed_request.lock().ok().and_then(|slot| slot.clone());
        let Some(request) = request else { return };
        let uploaded = self
            .seed
            .receipt(&job.id)
            .map(|receipt| receipt.uploaded_bytes)
            .unwrap_or(0);
        let record = PersistedSeed {
            request,
            state: state.to_owned(),
            uploaded_bytes: uploaded,
        };
        let _ = write_json(&job.queue_dir.join("seed.json"), &record);
    }

    fn sync_all_seed_statuses(&self) {
        let jobs: Vec<Arc<Job>> = self
            .jobs
            .lock()
            .map(|jobs| jobs.values().cloned().collect())
            .unwrap_or_default();
        for job in jobs {
            self.sync_seed_status(&job);
        }
    }

    /// Fold live seed state (peers, uploaded, guard pauses) into status.
    fn sync_seed_status(&self, job: &Job) {
        let Some(receipt) = self.seed.receipt(&job.id) else {
            return;
        };
        let mut changed = false;
        update_status(job, |status| {
            // Counters sync in memory only; persisting every uploaded-byte
            // delta would rewrite job.json at scrape frequency. Phase
            // transitions below persist immediately, and the daemon
            // checkpoints seed state periodically.
            status.uploaded_bytes = receipt.uploaded_bytes;
            status.peers_connected = receipt.peers_connected;
            match receipt.state.as_str() {
                "running" | "verifying" => {
                    if status.phase != AcquisitionPhase::Seeding {
                        status.phase = AcquisitionPhase::Seeding;
                        changed = true;
                    }
                }
                "paused" if status.phase == AcquisitionPhase::Seeding => {
                    status.phase = AcquisitionPhase::SeedPaused;
                    status.peers_connected = 0;
                    status.detail = Some(format!(
                        "seeding auto-paused: {}",
                        receipt.reason.as_deref().unwrap_or("paused")
                    ));
                    changed = true;
                }
                _ => {}
            }
        });
        if changed {
            let _ = job.persist();
            if receipt.state == "paused" {
                self.persist_seed(job, "paused");
            }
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
    let _ = fs::remove_dir_all(paths.dir.join("files"));
    if paths.dir.is_dir() && fs::read_dir(&paths.dir)?.next().is_none() {
        fs::remove_dir(&paths.dir)?;
    }
    Ok(())
}

/// Merge a re-add's options into a Failed job's retained options.
/// Trackers, webseeds and peers union (the new sources are the point of
/// the re-add); every other field takes the incoming explicit value.
fn merge_options(
    existing: &AcquisitionOptions,
    mut incoming: AcquisitionOptions,
) -> AcquisitionOptions {
    incoming.trackers = merged_trackers(&existing.trackers, &incoming.trackers);
    incoming.webseeds = webseed::merged_webseeds(&[&existing.webseeds, &incoming.webseeds]);
    let mut peers = existing.peers.clone();
    peers.extend(incoming.peers.iter().copied());
    peers.sort();
    peers.dedup();
    incoming.peers = peers;
    incoming.max_peers = incoming.max_peers.max(existing.max_peers);
    incoming
}

/// Merge a re-add's source into a Failed job's retained source. A torrent
/// payload upgrades a magnet (metadata no longer needs a peer); a magnet
/// re-add never downgrades a retained torrent; two magnets union their
/// trackers/webseeds/peers.
fn merge_spec(existing: &SourceSpec, incoming: SourceSpec) -> SourceSpec {
    match (existing, incoming) {
        (_, SourceSpec::Torrent { meta }) => SourceSpec::Torrent { meta },
        (SourceSpec::Torrent { meta }, SourceSpec::Magnet { .. }) => SourceSpec::Torrent {
            meta: Arc::clone(meta),
        },
        (SourceSpec::Magnet { magnet: old }, SourceSpec::Magnet { mut magnet }) => {
            magnet.trackers = merged_trackers(&old.trackers, &magnet.trackers);
            magnet.webseeds = webseed::merged_webseeds(&[&old.webseeds, &magnet.webseeds]);
            let mut peers = old.peers.clone();
            peers.extend(magnet.peers.iter().copied());
            peers.sort();
            peers.dedup();
            magnet.peers = peers;
            if magnet.display_name.is_none() {
                magnet.display_name = old.display_name.clone();
            }
            SourceSpec::Magnet { magnet }
        }
    }
}

/// Per-piece fetch budget. A flat io_timeout kills large pieces from slow
/// seeds (a 32 MiB piece at ~125 KiB/s needs ~4 minutes, not 10 s), so
/// the budget scales with piece size at a 64 KiB/s floor rate, bounded
/// above so a stalled peer still releases its claim in finite time.
/// Stall detection remains the socket io_timeout between blocks.
fn piece_budget(length: usize, io_timeout: Duration) -> Duration {
    const MIN_RATE_BYTES_PER_SEC: u64 = 64 * 1024;
    const MAX_BUDGET: Duration = Duration::from_secs(600);
    let scaled = Duration::from_secs((length as u64).div_ceil(MIN_RATE_BYTES_PER_SEC));
    io_timeout.max(scaled).min(MAX_BUDGET.max(io_timeout))
}

fn provenance_for(
    spec: &SourceSpec,
    options: &AcquisitionOptions,
    default_transport: &TransportProfile,
) -> SourceProvenance {
    let (source_kind, name, trackers, magnet_peers, source_webseeds) = match spec {
        SourceSpec::Torrent { meta } => (
            SourceKind::TorrentFile,
            Some(meta.name.clone()),
            meta.trackers.clone(),
            Vec::new(),
            meta.webseeds.clone(),
        ),
        SourceSpec::Magnet { magnet } => (
            SourceKind::Magnet,
            magnet.display_name.clone(),
            magnet.trackers.clone(),
            magnet.peers.clone(),
            magnet.webseeds.clone(),
        ),
    };
    let webseeds = webseed::merged_webseeds(&[&source_webseeds, &options.webseeds]);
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
        webseeds,
        license: options.license.clone(),
        durability: options.durability,
        independent_sources: options.independent_sources,
        seeders: options.seeders,
        source_health: options.source_health.clone(),
        content_id: options.expected_content_id.clone(),
        vfs_path: None,
        partial_state: None,
        transport_profile: options
            .transport
            .as_ref()
            .unwrap_or(default_transport)
            .to_string(),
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
    // A protected profile is checked before metadata, staging, tracker or any
    // peer socket. A tunnel that is absent at start never creates staging.
    ensure_transport(config)?;
    let mut started_announced = false;
    let mut discovery_peers = Vec::new();
    let mut tracker_errors = Vec::new();
    let mut meta = match &job.spec {
        SourceSpec::Torrent { meta } => (**meta).clone(),
        SourceSpec::Magnet { magnet } => {
            set_phase(job, AcquisitionPhase::FetchingMetadata, None);
            let trackers = merged_trackers(&magnet.trackers, &job.options.trackers);
            let (peers, errors) = announce_trackers(
                job,
                config,
                &trackers,
                &magnet.info_hash,
                0,
                0,
                0,
                TrackerEvent::Started,
            )?;
            started_announced = true;
            discovery_peers = peers;
            tracker_errors = errors;
            let peers = peers_for(job, &discovery_peers);
            // BEP 19 webseeds serve files, not the info dictionary: a
            // magnet still needs a peer (or tracker-found peer) for
            // metadata before any webseed piece can be verified.
            // fetch_metadata re-announces in bounded rounds before
            // giving up, so one refused/stale peer is not terminal.
            let webseed_note = if magnet.webseeds.is_empty() && job.options.webseeds.is_empty() {
                String::new()
            } else {
                format!(
                    "; {} webseed(s) carried but BEP 19 cannot supply magnet metadata",
                    magnet.webseeds.len() + job.options.webseeds.len()
                )
            };
            let metadata = fetch_metadata(
                job,
                config,
                &peers,
                &trackers,
                &magnet.info_hash,
                &tracker_errors,
                &webseed_note,
            )?;
            check_control(job)?;
            let mut meta = TorrentMeta::from_info(
                metadata,
                magnet.info_hash,
                magnet.trackers.clone(),
                magnet.display_name.clone(),
            )?;
            meta.webseeds = magnet.webseeds.clone();
            meta
        }
    };
    // Keep the caller's trackers in provenance even when a magnet or torrent
    // supplied its own list.
    meta.trackers = merged_trackers(&meta.trackers, &job.options.trackers);
    meta.webseeds = webseed::merged_webseeds(&[&meta.webseeds, &job.options.webseeds]);
    if !started_announced {
        let (peers, errors) = announce_trackers(
            job,
            config,
            &meta.trackers,
            &meta.info_hash,
            meta.total_length,
            0,
            0,
            TrackerEvent::Started,
        )?;
        discovery_peers = peers;
        tracker_errors = errors;
    }
    let all_peers = peers_for(job, &discovery_peers);
    if all_peers.is_empty() && meta.webseeds.is_empty() {
        return Err(Error::NoPeers(format!(
            "no peers supplied or discovered and no webseeds{}",
            format_tracker_errors(&tracker_errors)
        )));
    }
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
    let mut provenance = provenance_for(&job.spec, &job.options, &config.transport);
    provenance.trackers = meta.trackers.clone();
    provenance.peers = all_peers.iter().map(|peer| peer.to_string()).collect();
    provenance.webseeds = meta.webseeds.clone();
    let staging = Staging::open(&paths, &meta, provenance)?;
    update_status(job, |status| {
        status.total_bytes = meta.total_length;
        status.piece_count = meta.piece_count();
        status.downloaded_bytes = staging.state.downloaded_bytes;
        status.verified_pieces = staging.state.have.iter().filter(|have| **have).count();
        status.provenance.partial_state = Some(paths.state.clone());
        status.provenance.trackers = meta.trackers.clone();
        status.provenance.peers = all_peers.iter().map(|peer| peer.to_string()).collect();
        status.provenance.webseeds = meta.webseeds.clone();
        status.phase = AcquisitionPhase::Downloading;
        status.detail = Some("downloading verified pieces".into());
    });
    write_json(&paths.provenance, &staging.state.source)?;

    let staging = Mutex::new(staging);
    let download = download_pieces(job, config, &meta, &all_peers, &meta.webseeds, &staging);
    let staging = staging
        .into_inner()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    download?;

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
    provenance.partial_state = Some(paths.state.clone());
    let registered_root;
    let mut acquired_files = Vec::new();
    if meta.multi_file {
        let root = normalize_vfs_root(&job.options.output_path);
        provenance.vfs_path = Some(root.clone());
        let files_root = paths.dir.join("files");
        let _ = fs::remove_dir_all(&files_root);
        fs::create_dir_all(&files_root)?;
        for file in &meta.files {
            let target = files_root.join(file.path.iter().collect::<PathBuf>());
            if let Some(parent) = target.parent() {
                fs::create_dir_all(parent)?;
            }
            materialize_file(&paths.file, &target, file.offset, file.length)?;
            let file_id = blake3_file(&target)?;
            let vfs_path = join_vfs_path(&root, &file.relative_path());
            let outcome = config.registrar.register(
                &vfs_path,
                &target,
                &file_id,
                &job.options.media_type,
                &provenance,
            )?;
            verify_registration(&outcome, &file_id)?;
            acquired_files.push(AcquiredFile {
                path: outcome.path,
                length: file.length,
                content_id: file_id,
            });
        }
        let _ = fs::remove_dir_all(&files_root);
        provenance.vfs_path = Some(root.clone());
        registered_root = root;
    } else {
        let outcome = config.registrar.register(
            &job.options.output_path,
            &paths.file,
            &actual,
            &job.options.media_type,
            &provenance,
        )?;
        verify_registration(&outcome, &actual)?;
        registered_root = outcome.path.clone();
        provenance.vfs_path = Some(outcome.path.clone());
        acquired_files.push(AcquiredFile {
            path: outcome.path,
            length: meta.total_length,
            content_id: actual.clone(),
        });
    }
    provenance.partial_state = None;
    write_json(&paths.provenance, &provenance)?;
    // Best-effort completed announce after verification and registration. A
    // tracker outage never invalidates already verified, registered bytes.
    let _ = announce_trackers(
        job,
        config,
        &meta.trackers,
        &meta.info_hash,
        0,
        meta.total_length,
        0,
        TrackerEvent::Completed,
    );
    let _ = fs::remove_file(&paths.state);
    let _ = fs::remove_file(&paths.file);
    update_status(job, |status| {
        status.phase = AcquisitionPhase::Complete;
        status.content_id = Some(actual.clone());
        status.vfs_path = Some(registered_root.clone());
        status.downloaded_bytes = meta.total_length;
        status.verified_pieces = meta.piece_count();
        status.peers_connected = 0;
        status.provenance = provenance.clone();
        status.files = acquired_files.clone();
        status.detail = Some("whole-file hash verified; VFS entry registered".into());
    });
    Ok(())
}

fn merged_trackers(first: &[String], second: &[String]) -> Vec<String> {
    let mut trackers: Vec<String> = first.iter().chain(second.iter()).cloned().collect();
    trackers.sort();
    trackers.dedup();
    trackers
}

#[allow(clippy::too_many_arguments)]
fn announce_trackers(
    job: &Job,
    config: &ManagerConfig,
    trackers: &[String],
    info_hash: &[u8; 20],
    left: u64,
    downloaded: u64,
    uploaded: u64,
    event: TrackerEvent,
) -> Result<(Vec<SocketAddr>, Vec<String>), Error> {
    let mut peers = Vec::new();
    let mut errors = Vec::new();
    for tracker_url in trackers {
        check_control(job)?;
        ensure_transport(config)?;
        let request = AnnounceRequest {
            tracker_url,
            info_hash,
            peer_id: &job.peer_id,
            port: config.announce_port,
            downloaded,
            left,
            uploaded,
            event,
            // Candidate pool for refill/churn, not the live-peer cap.
            max_peers: job.options.max_peers.max(1).saturating_mul(4).min(256),
        };
        match tracker::announce(
            &request,
            &config.transport,
            config.tunnel_probe.as_ref(),
            config.io_timeout,
        ) {
            Ok(response) => peers.extend(response.peers),
            Err(error) => errors.push(format!("{tracker_url}: {error}")),
        }
    }
    peers.sort();
    peers.dedup();
    Ok((peers, errors))
}

fn format_tracker_errors(errors: &[String]) -> String {
    if errors.is_empty() {
        String::new()
    } else {
        format!(" (tracker errors: {})", errors.join("; "))
    }
}

fn normalize_vfs_root(path: &str) -> String {
    let trimmed = path.trim_end_matches('/');
    if trimmed.is_empty() {
        "/".into()
    } else {
        trimmed.to_owned()
    }
}

fn join_vfs_path(root: &str, relative: &str) -> String {
    if root == "/" {
        format!("/{relative}")
    } else if root.ends_with('/') {
        format!("{root}{relative}")
    } else {
        format!("{root}/{relative}")
    }
}

fn materialize_file(flat: &Path, target: &Path, offset: u64, length: u64) -> Result<(), Error> {
    let mut source = File::open(flat)?;
    source.seek(SeekFrom::Start(offset))?;
    let mut destination = File::create(target)?;
    let copied = std::io::copy(&mut source.take(length), &mut destination)?;
    if copied != length {
        return Err(Error::Internal(format!(
            "materialized {} bytes for {} (wanted {length})",
            copied,
            target.display()
        )));
    }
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

fn guard<'a, T>(mutex: &'a Mutex<T>) -> MutexGuard<'a, T> {
    mutex
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// What a peer worker should do next, decided under the scheduler lock.
#[derive(Debug, PartialEq, Eq)]
enum Claim {
    /// Fetch this piece (claim count already incremented).
    Piece(usize),
    /// Every piece is verified.
    Done,
    /// This peer has remaining pieces, but all are claimed by others and
    /// unclaimed work remains elsewhere; wait for endgame or a release.
    Wait,
    /// This peer has none of the remaining pieces; refill the slot.
    Useless,
}

/// Shared piece scheduler for one job: verified set, per-piece claim
/// counts, availability counts from peer bitfields, the optional stream
/// window, and the untried-address queue used for refill. Total connect
/// attempts are bounded by the address list: each address is popped once.
struct Scheduler {
    have: Vec<bool>,
    claims: Vec<usize>,
    availability: Vec<usize>,
    stream_window: Option<StreamWindow>,
    untried: VecDeque<SocketAddr>,
    errors: Vec<String>,
}

impl Scheduler {
    fn new(
        have: Vec<bool>,
        stream_window: Option<StreamWindow>,
        untried: VecDeque<SocketAddr>,
    ) -> Self {
        let piece_count = have.len();
        Self {
            have,
            claims: vec![0; piece_count],
            availability: vec![0; piece_count],
            stream_window,
            untried,
            errors: Vec::new(),
        }
    }

    fn add_availability(&mut self, snapshot: &[bool]) {
        for (count, has) in self.availability.iter_mut().zip(snapshot) {
            if *has {
                *count += 1;
            }
        }
    }

    fn remove_availability(&mut self, snapshot: &[bool]) {
        for (count, has) in self.availability.iter_mut().zip(snapshot) {
            if *has {
                *count = count.saturating_sub(1);
            }
        }
    }

    /// Claim the next piece for a peer with `peer_have` availability.
    /// Stream-window pieces go first in index order (playback deadline);
    /// outside the window the rarest piece wins, ties by lowest index.
    /// Duplicate claims are allowed only in the endgame: pieces remain
    /// but every remaining piece is already claimed.
    fn claim(&mut self, peer_have: &[bool]) -> Claim {
        if self.all_have() {
            return Claim::Done;
        }
        let candidates: Vec<usize> = (0..self.have.len())
            .filter(|&index| !self.have[index] && peer_have.get(index).copied().unwrap_or(false))
            .collect();
        if candidates.is_empty() {
            return Claim::Useless;
        }
        let unclaimed: Vec<usize> = candidates
            .iter()
            .copied()
            .filter(|&index| self.claims[index] == 0)
            .collect();
        let pool = if !unclaimed.is_empty() {
            unclaimed
        } else if (0..self.have.len()).any(|index| !self.have[index] && self.claims[index] == 0) {
            return Claim::Wait;
        } else {
            candidates // endgame: duplicate claims, first verified write wins
        };
        let chosen = pool
            .iter()
            .copied()
            .filter(|&index| {
                self.stream_window
                    .is_some_and(|window| window.contains(index))
            })
            .min()
            .or_else(|| {
                pool.iter()
                    .copied()
                    .min_by_key(|&index| (self.availability[index], index))
            })
            .expect("pool is non-empty");
        self.claims[chosen] += 1;
        Claim::Piece(chosen)
    }

    fn release(&mut self, index: usize) {
        self.claims[index] = self.claims[index].saturating_sub(1);
    }

    fn complete(&mut self, index: usize) {
        self.have[index] = true;
        self.release(index);
    }

    fn all_have(&self) -> bool {
        self.have.iter().all(|have| *have)
    }

    fn record_error(&mut self, error: String) {
        if self.errors.len() >= 16 {
            self.errors.remove(0);
        }
        self.errors.push(error);
    }
}

fn connect_one(
    address: SocketAddr,
    info_hash: &[u8; 20],
    peer_id: &[u8; 20],
    piece_count: usize,
    config: &ManagerConfig,
) -> Result<Peer, Error> {
    let mut peer = Peer::connect(
        address,
        info_hash,
        peer_id,
        &config.transport,
        config.tunnel_probe.as_ref(),
        config.connect_timeout,
    )?;
    peer.set_io_timeout(config.io_timeout);
    // Callers connect in parallel waves, so the unchoke wait keeps the
    // full io_timeout without serializing wall time across peers.
    peer.prepare(piece_count, Instant::now() + config.io_timeout)?;
    Ok(peer)
}

/// Connect up to `max_peers` live peers in parallel waves (one scoped
/// thread per candidate in the wave). Failed/choked candidates do not
/// shrink the pool: the next wave tries fresh addresses until the pool
/// is full or addresses run out. Returns live peers plus the untried
/// addresses, which workers draw on for refill.
fn connect_peers(
    addresses: &[SocketAddr],
    info_hash: &[u8; 20],
    peer_id: &[u8; 20],
    piece_count: usize,
    config: &ManagerConfig,
    max_peers: usize,
) -> Result<(Vec<Peer>, VecDeque<SocketAddr>), Error> {
    let mut peers = Vec::new();
    let mut errors = Vec::new();
    let mut next = 0usize;
    while peers.len() < max_peers && next < addresses.len() {
        let wave_len = (max_peers - peers.len()).min(addresses.len() - next);
        let wave = &addresses[next..next + wave_len];
        next += wave_len;
        let results: Vec<(SocketAddr, Result<Peer, Error>)> = thread::scope(|scope| {
            let handles: Vec<_> = wave
                .iter()
                .map(|address| {
                    scope.spawn(move || {
                        (
                            *address,
                            connect_one(*address, info_hash, peer_id, piece_count, config),
                        )
                    })
                })
                .collect();
            handles
                .into_iter()
                .zip(wave.iter())
                .map(|(handle, address)| {
                    handle.join().unwrap_or_else(|_| {
                        (
                            *address,
                            Err(Error::Internal("connect thread panicked".into())),
                        )
                    })
                })
                .collect()
        });
        for (address, result) in results {
            match result {
                Ok(peer) => peers.push(peer),
                Err(error) => errors.push(format!("{address}: {error}")),
            }
        }
    }
    if peers.is_empty() {
        return Err(Error::NoPeers(if errors.is_empty() {
            "no peer addresses supplied".into()
        } else {
            errors.join("; ")
        }));
    }
    Ok((peers, addresses[next..].iter().copied().collect()))
}

struct DownloadCtx<'a> {
    job: &'a Job,
    config: &'a ManagerConfig,
    meta: &'a TorrentMeta,
    scheduler: &'a Mutex<Scheduler>,
    staging: &'a Mutex<Staging>,
    live: &'a AtomicUsize,
    stop: &'a AtomicBool,
    fatal: &'a Mutex<Option<String>>,
}

/// Download every missing piece with one worker thread per live peer.
/// Workers claim from the shared scheduler, hash-verify before writing,
/// and refill their slot from untried addresses on peer failure, so the
/// pool does not shrink to the first peer that happened to answer. If a
/// whole candidate pool is exhausted with pieces remaining, re-announce
/// to the trackers for fresh candidates (bounded rounds) instead of
/// failing on the first peer list.
fn download_pieces(
    job: &Job,
    config: &ManagerConfig,
    meta: &TorrentMeta,
    all_peers: &[SocketAddr],
    webseeds: &[String],
    staging: &Mutex<Staging>,
) -> Result<(), Error> {
    // Bounded rounds: progress resets the no-progress counter, so a job
    // that keeps verifying pieces keeps refilling/re-announcing, while a
    // job making no progress fails after a small bounded number of
    // rounds instead of on the first peer timeout.
    const MAX_ROUNDS: usize = 8;
    const MAX_NO_PROGRESS_ROUNDS: usize = 3;
    let mut candidates: Vec<SocketAddr> = all_peers.to_vec();
    let mut seen: Vec<SocketAddr> = Vec::new();
    let mut last_errors: Vec<String> = Vec::new();
    let mut no_progress_rounds = 0usize;
    let mut round = 0usize;
    loop {
        let have = guard(staging).state.have.clone();
        if have.iter().all(|have| *have) {
            return Ok(()); // resumed complete (or zero pieces): no peers needed
        }
        let verified_before = have.iter().filter(|have| **have).count();
        seen.extend(candidates.iter().copied());
        let (peers, untried) = if candidates.is_empty() {
            (Vec::new(), VecDeque::new())
        } else {
            match connect_peers(
                &candidates,
                &meta.info_hash,
                &job.peer_id,
                meta.piece_count(),
                config,
                job.options.max_peers.max(1),
            ) {
                Ok(connected) => connected,
                Err(error) => {
                    last_errors.push(error.to_string());
                    (Vec::new(), VecDeque::new())
                }
            }
        };
        // Webseed workers join every round (bounded by the round caps):
        // a mirror that transiently errored gets another chance after
        // re-announce, and a poisoned seed is re-dropped on hash
        // mismatch each round without ever committing unverified bytes.
        let webseed_workers = webseeds.len().min(webseed::MAX_WEBSEED_WORKERS);
        if !peers.is_empty() || webseed_workers > 0 {
            let scheduler = Mutex::new(Scheduler::new(have, job.options.stream_window, untried));
            {
                let mut scheduler = guard(&scheduler);
                for peer in &peers {
                    scheduler.add_availability(&peer.have_snapshot());
                }
            }
            let live = AtomicUsize::new(0);
            let stop = AtomicBool::new(false);
            let fatal = Mutex::new(None);
            update_status(job, |status| {
                status.peers_connected = peers.len() + webseed_workers;
            });
            let seed_queue: Mutex<VecDeque<String>> =
                Mutex::new(webseeds.iter().cloned().collect());
            let ctx = DownloadCtx {
                job,
                config,
                meta,
                scheduler: &scheduler,
                staging,
                live: &live,
                stop: &stop,
                fatal: &fatal,
            };
            thread::scope(|scope| {
                for peer in peers {
                    scope.spawn(|| peer_worker(&ctx, peer));
                }
                for _ in 0..webseed_workers {
                    scope.spawn(|| webseed_worker(&ctx, &seed_queue));
                }
            });
            update_status(job, |status| {
                status.peers_connected = 0;
            });
            if guard(&scheduler).all_have() {
                return Ok(());
            }
            // Pause/cancel and transport loss are observed by workers
            // between pieces; re-checking here returns the precise error.
            check_control(job)?;
            ensure_transport(config)?;
            if let Some(fatal) = guard(&fatal).clone() {
                return Err(Error::Internal(fatal));
            }
            last_errors.extend(guard(&scheduler).errors.iter().cloned());
        }
        let verified_after = guard(staging)
            .state
            .have
            .iter()
            .filter(|have| **have)
            .count();
        if verified_after > verified_before {
            no_progress_rounds = 0;
        } else {
            no_progress_rounds += 1;
        }
        round += 1;
        if round >= MAX_ROUNDS || no_progress_rounds >= MAX_NO_PROGRESS_ROUNDS {
            break;
        }
        check_control(job)?;
        ensure_transport(config)?;
        // Backoff between refill/re-announce rounds, bounded.
        thread::sleep(Duration::from_millis(500 * round.min(4) as u64));
        if meta.trackers.is_empty() {
            // No tracker to re-announce to: retry the explicit peer set
            // (a choked/timed-out peer may serve on a fresh connection).
            candidates = all_peers.to_vec();
            if candidates.is_empty() && webseeds.is_empty() {
                break;
            }
            continue;
        }
        let downloaded = guard(staging).state.downloaded_bytes;
        let (discovered, tracker_errors) = announce_trackers(
            job,
            config,
            &meta.trackers,
            &meta.info_hash,
            meta.total_length.saturating_sub(downloaded),
            downloaded,
            0,
            TrackerEvent::Started,
        )?;
        last_errors.extend(tracker_errors);
        let discovered = peers_for(job, &discovered);
        let fresh: Vec<SocketAddr> = discovered
            .iter()
            .copied()
            .filter(|address| !seen.contains(address))
            .collect();
        // Prefer untried addresses; if the tracker only returns known
        // peers, retry them rather than failing while a seed exists.
        candidates = if fresh.is_empty() { discovered } else { fresh };
        if candidates.is_empty() && webseeds.is_empty() {
            break;
        }
    }
    let remaining = guard(staging)
        .state
        .have
        .iter()
        .filter(|have| !**have)
        .count();
    if remaining == 0 {
        return Ok(());
    }
    check_control(job)?;
    ensure_transport(config)?;
    Err(Error::NoPeers(format!(
        "{remaining} piece(s) remain and no live peer, refill candidate or webseed can serve them{}",
        if last_errors.is_empty() {
            String::new()
        } else {
            format!(" ({})", last_errors.join("; "))
        }
    )))
}

/// Replace a dead/useless peer from the untried-address queue. Each
/// address is attempted at most once across all workers.
fn refill_peer(ctx: &DownloadCtx, registered: &mut Option<Vec<bool>>) -> Option<Peer> {
    if let Some(old) = registered.take() {
        guard(ctx.scheduler).remove_availability(&old);
    }
    loop {
        if ctx.stop.load(Ordering::SeqCst)
            || check_control(ctx.job).is_err()
            || ensure_transport(ctx.config).is_err()
        {
            return None;
        }
        let address = guard(ctx.scheduler).untried.pop_front()?;
        match connect_one(
            address,
            &ctx.meta.info_hash,
            &ctx.job.peer_id,
            ctx.meta.piece_count(),
            ctx.config,
        ) {
            Ok(peer) => {
                let snapshot = peer.have_snapshot();
                guard(ctx.scheduler).add_availability(&snapshot);
                *registered = Some(snapshot);
                return Some(peer);
            }
            Err(error) => {
                guard(ctx.scheduler).record_error(format!("{address}: {error}"));
            }
        }
    }
}

fn peer_worker(ctx: &DownloadCtx, mut peer: Peer) {
    ctx.live.fetch_add(1, Ordering::SeqCst);
    // Availability for the initial peers was registered by the caller.
    let mut registered: Option<Vec<bool>> = Some(peer.have_snapshot());
    'worker: loop {
        if ctx.stop.load(Ordering::SeqCst)
            || check_control(ctx.job).is_err()
            || ensure_transport(ctx.config).is_err()
        {
            break;
        }
        // Re-snapshot between pieces so Have updates learned mid-flight
        // feed the scheduler's availability counts.
        let snapshot = peer.have_snapshot();
        if registered.as_deref() != Some(snapshot.as_slice()) {
            let mut scheduler = guard(ctx.scheduler);
            if let Some(old) = &registered {
                scheduler.remove_availability(old);
            }
            scheduler.add_availability(&snapshot);
            drop(scheduler);
            registered = Some(snapshot.clone());
        }
        // Bind first: a guard temporary in the match scrutinee would be
        // held for the whole match and deadlock the arms below.
        let claim = guard(ctx.scheduler).claim(&snapshot);
        match claim {
            Claim::Done => break,
            Claim::Wait => thread::sleep(Duration::from_millis(10)),
            Claim::Useless => match refill_peer(ctx, &mut registered) {
                Some(replacement) => peer = replacement,
                None => break,
            },
            Claim::Piece(index) => {
                let length = ctx.meta.piece_size(index);
                let deadline = Instant::now() + piece_budget(length, ctx.config.io_timeout);
                match peer.fetch_piece(index, length, deadline) {
                    Ok(piece) if ctx.meta.verify_piece(index, &piece) => {
                        if commit_piece(ctx, index, &piece) {
                            break 'worker;
                        }
                    }
                    Ok(_) => {
                        guard(ctx.scheduler).release(index);
                        guard(ctx.scheduler).record_error(
                            Error::HashMismatch {
                                piece: index,
                                expected: hex::encode(&ctx.meta.pieces[index]),
                            }
                            .to_string(),
                        );
                        match refill_peer(ctx, &mut registered) {
                            Some(replacement) => peer = replacement,
                            None => break,
                        }
                    }
                    Err(error) => {
                        guard(ctx.scheduler).release(index);
                        guard(ctx.scheduler).record_error(error.to_string());
                        match refill_peer(ctx, &mut registered) {
                            Some(replacement) => peer = replacement,
                            None => break,
                        }
                    }
                }
            }
        }
    }
    if let Some(old) = registered.take() {
        guard(ctx.scheduler).remove_availability(&old);
    }
    ctx.live.fetch_sub(1, Ordering::SeqCst);
}

/// Write one hash-verified piece and mark the claim complete. Shared by
/// peer and webseed workers so both sources get identical journaling,
/// endgame-duplicate and status semantics. Returns true when the worker
/// must stop (fatal staging error or a stop request).
fn commit_piece(ctx: &DownloadCtx, index: usize, piece: &[u8]) -> bool {
    let mut status_update = None;
    {
        let mut staging = guard(ctx.staging);
        // Endgame duplicate: first verified write wins,
        // later copies are discarded without recounting.
        if !staging.state.have[index] {
            match staging.write_piece(index, piece) {
                Ok(()) => {
                    ctx.config.metrics.record_download(
                        piece.len() as u64,
                        EgressProfile::from_transport(&ctx.config.transport),
                    );
                    status_update = Some((
                        staging.state.downloaded_bytes,
                        staging.state.have.iter().filter(|have| **have).count(),
                    ));
                }
                Err(error) => {
                    *guard(ctx.fatal) = Some(error.to_string());
                    ctx.stop.store(true, Ordering::SeqCst);
                }
            }
        }
    }
    guard(ctx.scheduler).complete(index);
    if let Some((downloaded, verified)) = status_update {
        update_status(ctx.job, |status| {
            status.downloaded_bytes = downloaded;
            status.verified_pieces = verified;
            status.peers_connected = ctx.live.load(Ordering::SeqCst);
        });
    }
    ctx.stop.load(Ordering::SeqCst)
}

/// One BEP 19 webseed worker: a peer-equivalent scheduler participant
/// with all-pieces availability. It claims pieces like a peer, fetches
/// them as per-file range requests through the job's transport profile,
/// and only hash-verified pieces are committed. A seed that serves a
/// hash-mismatching piece is dropped as poisoned; a seed that errors
/// three times in a row is dropped; either way the worker moves to the
/// next seed in the queue and peers keep serving released claims.
fn webseed_worker(ctx: &DownloadCtx, seed_queue: &Mutex<VecDeque<String>>) {
    const MAX_CONSECUTIVE_FAILURES: usize = 3;
    ctx.live.fetch_add(1, Ordering::SeqCst);
    let all_have = vec![true; ctx.meta.piece_count()];
    guard(ctx.scheduler).add_availability(&all_have);
    'seeds: loop {
        let Some(seed) = guard(seed_queue).pop_front() else {
            break;
        };
        let mut client = match WebSeedClient::new(&seed) {
            Ok(client) => client,
            Err(error) => {
                guard(ctx.scheduler).record_error(error.to_string());
                continue;
            }
        };
        let mut failures = 0usize;
        loop {
            if ctx.stop.load(Ordering::SeqCst)
                || check_control(ctx.job).is_err()
                || ensure_transport(ctx.config).is_err()
            {
                break 'seeds;
            }
            // Bind first: a guard temporary in the match scrutinee would
            // be held for the whole match and deadlock the arms below.
            let claim = guard(ctx.scheduler).claim(&all_have);
            match claim {
                Claim::Done | Claim::Useless => break 'seeds,
                Claim::Wait => thread::sleep(Duration::from_millis(10)),
                Claim::Piece(index) => {
                    let deadline = Instant::now()
                        + piece_budget(ctx.meta.piece_size(index), ctx.config.io_timeout);
                    let fetched = client.fetch_piece(
                        ctx.meta,
                        index,
                        &ctx.config.transport,
                        ctx.config.tunnel_probe.as_ref(),
                        ctx.config.connect_timeout,
                        ctx.config.io_timeout,
                        deadline,
                    );
                    match fetched {
                        Ok(piece) if ctx.meta.verify_piece(index, &piece) => {
                            failures = 0;
                            if commit_piece(ctx, index, &piece) {
                                break 'seeds;
                            }
                        }
                        Ok(_) => {
                            guard(ctx.scheduler).release(index);
                            guard(ctx.scheduler).record_error(
                                Error::HashMismatch {
                                    piece: index,
                                    expected: hex::encode(&ctx.meta.pieces[index]),
                                }
                                .to_string(),
                            );
                            break; // poisoned seed: next mirror, if any
                        }
                        Err(error) => {
                            guard(ctx.scheduler).release(index);
                            guard(ctx.scheduler)
                                .record_error(format!("webseed {}: {error}", client.origin()));
                            failures += 1;
                            if failures >= MAX_CONSECUTIVE_FAILURES {
                                break;
                            }
                            thread::sleep(Duration::from_millis(50 * failures as u64));
                        }
                    }
                }
            }
        }
    }
    guard(ctx.scheduler).remove_availability(&all_have);
    ctx.live.fetch_sub(1, Ordering::SeqCst);
}

fn fetch_metadata(
    job: &Job,
    config: &ManagerConfig,
    peers: &[SocketAddr],
    trackers: &[String],
    info_hash: &[u8; 20],
    initial_tracker_errors: &[String],
    webseed_note: &str,
) -> Result<Vec<u8>, Error> {
    // Bounded re-announce rounds: one refused/stale metadata peer (the
    // IA failure shape) must not terminally fail the job while trackers
    // may return a fresh peer. Fresh addresses are tried first; known
    // addresses are retried only when the tracker returns nothing new.
    const MAX_METADATA_ROUNDS: usize = 3;
    let mut errors: Vec<String> = initial_tracker_errors.to_vec();
    let mut tried: Vec<SocketAddr> = Vec::new();
    let mut candidates: Vec<SocketAddr> = peers.to_vec();
    for round in 0..MAX_METADATA_ROUNDS {
        for address in candidates.iter().take(job.options.max_peers.max(1)) {
            check_control(job)?;
            ensure_transport(config)?;
            if !tried.contains(address) {
                tried.push(*address);
            }
            match Peer::connect(
                *address,
                info_hash,
                &job.peer_id,
                &config.transport,
                config.tunnel_probe.as_ref(),
                config.connect_timeout,
            ) {
                Ok(mut peer) => {
                    peer.set_io_timeout(config.io_timeout);
                    let deadline = Instant::now() + config.io_timeout;
                    match peer.fetch_metadata(config.metadata_limit, deadline) {
                        Ok(metadata) if peer.metadata_hash_matches(&metadata, info_hash) => {
                            return Ok(metadata);
                        }
                        Ok(_) => {
                            errors.push(format!("{address}: metadata does not match info hash"))
                        }
                        Err(error) => errors.push(format!("{address}: {error}")),
                    }
                }
                Err(error) => errors.push(format!("{address}: {error}")),
            }
        }
        if round + 1 >= MAX_METADATA_ROUNDS || trackers.is_empty() {
            break;
        }
        check_control(job)?;
        ensure_transport(config)?;
        thread::sleep(Duration::from_millis(500 * (round + 1) as u64));
        let (discovered, tracker_errors) = announce_trackers(
            job,
            config,
            trackers,
            info_hash,
            0,
            0,
            0,
            TrackerEvent::Started,
        )?;
        errors.extend(tracker_errors);
        let discovered = peers_for(job, &discovered);
        let fresh: Vec<SocketAddr> = discovered
            .iter()
            .copied()
            .filter(|address| !tried.contains(address))
            .collect();
        candidates = if fresh.is_empty() { discovered } else { fresh };
        if candidates.is_empty() {
            break;
        }
    }
    Err(Error::NoPeers(format!(
        "magnet has no usable peers{}{webseed_note}",
        if errors.is_empty() {
            String::new()
        } else {
            format!(" ({})", errors.join("; "))
        }
    )))
}

fn peers_for(job: &Job, discovered: &[SocketAddr]) -> Vec<SocketAddr> {
    let mut peers = job.options.peers.clone();
    if let SourceSpec::Magnet { magnet } = &job.spec {
        peers.extend(magnet.peers.iter().copied());
    }
    peers.extend(discovered.iter().copied());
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

fn announce_stopped(job: &Job, config: &ManagerConfig) {
    let trackers = match &job.spec {
        SourceSpec::Torrent { meta } => merged_trackers(&meta.trackers, &job.options.trackers),
        SourceSpec::Magnet { magnet } => merged_trackers(&magnet.trackers, &job.options.trackers),
    };
    if trackers.is_empty() {
        return;
    }
    let info_hash = job.spec.info_hash();
    let (downloaded, total) = job
        .status
        .lock()
        .map(|status| (status.downloaded_bytes, status.total_bytes))
        .unwrap_or((0, 0));
    for tracker_url in trackers {
        if ensure_transport(config).is_err() {
            continue;
        }
        let request = AnnounceRequest {
            tracker_url: &tracker_url,
            info_hash: &info_hash,
            peer_id: &job.peer_id,
            port: config.announce_port,
            downloaded,
            left: total.saturating_sub(downloaded),
            uploaded: 0,
            event: TrackerEvent::Stopped,
            max_peers: job.options.max_peers.max(1),
        };
        let _ = tracker::announce(
            &request,
            &config.transport,
            config.tunnel_probe.as_ref(),
            config.io_timeout,
        );
    }
}

fn finish_job(job: &Job, config: &ManagerConfig, result: Result<(), Error>) {
    match result {
        Ok(()) => {}
        Err(Error::Paused) => {
            if let Ok(mut status) = job.status.lock() {
                status.phase = AcquisitionPhase::Paused;
                status.detail = Some("paused; verified pieces retained".into());
                status.updated_at_ms = now_ms();
            }
            let _ = job.persist();
        }
        Err(Error::Cancelled) => {
            announce_stopped(job, config);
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
            if let Ok(mut status) = job.status.lock() {
                status.phase = AcquisitionPhase::Cancelled;
                status.detail = Some("cancelled; partial bytes removed".into());
                status.updated_at_ms = now_ms();
                status.provenance.partial_state = None;
            }
            let _ = job.persist();
        }
        Err(error) => {
            if let Ok(mut status) = job.status.lock() {
                status.phase = AcquisitionPhase::Failed;
                status.detail = Some(error.to_string());
                status.updated_at_ms = now_ms();
            }
            let _ = job.persist();
        }
    }
}

fn set_phase(job: &Job, phase: AcquisitionPhase, detail: Option<String>) {
    if let Ok(mut status) = job.status.lock() {
        status.phase = phase;
        status.detail = detail;
        status.updated_at_ms = now_ms();
    }
    let _ = job.persist();
}

fn update_status(job: &Job, update: impl FnOnce(&mut AcquisitionStatus)) {
    if let Ok(mut status) = job.status.lock() {
        update(&mut status);
        status.updated_at_ms = now_ms();
    }
    let _ = job.persist();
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
    ContentId::parse(&format!("blake3:{}", hasher.finalize().to_hex()))
        .map_err(|error| Error::Internal(format!("blake3 content id: {error}")))
}

fn write_atomic(path: &Path, bytes: &[u8]) -> Result<(), Error> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let nonce = TEMP_COUNTER.fetch_add(1, Ordering::Relaxed);
    let temporary = path.with_extension(format!("tmp-{}-{nonce}", std::process::id()));
    fs::write(&temporary, bytes)?;
    fs::rename(temporary, path)?;
    Ok(())
}

fn write_json(path: &Path, value: &impl Serialize) -> Result<(), Error> {
    write_atomic(path, &serde_json::to_vec_pretty(value)?)
}

fn now_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_millis() as u64)
        .unwrap_or(0)
}

#[cfg(test)]
mod scheduler_tests {
    use super::*;

    fn scheduler(have: Vec<bool>, window: Option<StreamWindow>) -> Scheduler {
        Scheduler::new(have, window, VecDeque::new())
    }

    #[test]
    fn rarest_first_then_lowest_index() {
        let mut scheduler = scheduler(vec![false; 4], None);
        // Availability: piece0=3, piece1=1, piece2=2, piece3=1.
        scheduler.add_availability(&[true, true, true, true]);
        scheduler.add_availability(&[true, false, true, false]);
        scheduler.add_availability(&[true, false, false, false]);
        let all = [true; 4];
        assert_eq!(scheduler.claim(&all), Claim::Piece(1));
        assert_eq!(scheduler.claim(&all), Claim::Piece(3));
        assert_eq!(scheduler.claim(&all), Claim::Piece(2));
        assert_eq!(scheduler.claim(&all), Claim::Piece(0));
    }

    #[test]
    fn stream_window_claimed_in_index_order_first() {
        let mut scheduler = scheduler(vec![false; 6], Some(StreamWindow::new(2, 4)));
        // Piece 0 is rarest, but the window deadline wins.
        scheduler.add_availability(&[false, true, true, true, true, true]);
        scheduler.add_availability(&[false, true, true, true, true, true]);
        let all = [true; 6];
        assert_eq!(scheduler.claim(&all), Claim::Piece(2));
        assert_eq!(scheduler.claim(&all), Claim::Piece(3));
        // Window exhausted: rarest-first resumes (piece 0, availability 0).
        assert_eq!(scheduler.claim(&all), Claim::Piece(0));
    }

    #[test]
    fn endgame_allows_duplicate_claims_only() {
        let mut scheduler = scheduler(vec![false; 2], None);
        scheduler.add_availability(&[true, true]);
        let all = [true; 2];
        assert_eq!(scheduler.claim(&all), Claim::Piece(0));
        // Piece 1 is still unclaimed, so no duplicate of piece 0 yet for a
        // peer that only has piece 0: it waits.
        assert_eq!(scheduler.claim(&[true, false]), Claim::Wait);
        assert_eq!(scheduler.claim(&all), Claim::Piece(1));
        // Endgame: everything remaining is claimed, duplicates allowed.
        assert_eq!(scheduler.claim(&[true, false]), Claim::Piece(0));
        scheduler.complete(0);
        scheduler.complete(1);
        assert_eq!(scheduler.claim(&all), Claim::Done);
    }

    #[test]
    fn released_claim_is_claimable_again() {
        let mut scheduler = scheduler(vec![false; 1], None);
        assert_eq!(scheduler.claim(&[true]), Claim::Piece(0));
        scheduler.release(0);
        assert_eq!(scheduler.claim(&[true]), Claim::Piece(0));
        assert_eq!(scheduler.claim(&[false]), Claim::Useless);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn piece_budget_scales_for_large_pieces_and_stays_bounded() {
        let io = Duration::from_secs(10);
        // Small pieces keep the io_timeout floor.
        assert_eq!(piece_budget(256 * 1024, io), io);
        // A 32 MiB piece (AT shape) gets minutes, not 10 s: 32 MiB at
        // the 64 KiB/s floor rate is 512 s.
        assert_eq!(piece_budget(32 * 1024 * 1024, io), Duration::from_secs(512));
        // Bounded above even for absurd piece sizes.
        assert_eq!(piece_budget(usize::MAX / 2, io), Duration::from_secs(600));
    }
}
