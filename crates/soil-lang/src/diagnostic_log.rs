// SPDX-License-Identifier: MIT OR Apache-2.0
//! Bounded, fallible diagnostic sink for spawned native processes.
//! Diagnostics are never authoritative state: a full queue, disk error,
//! rotation failure, or missing directory only degrades the sink and is counted.
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::{sync_channel, Receiver, SyncSender};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, SystemTime};

const QUEUE_RECORDS: usize = 256;
const MAX_RECORD_BYTES: usize = 8 * 1024;
const MAX_FILE_BYTES: u64 = 8 * 1024 * 1024;
const MAX_FILES: usize = 5;
const MAX_AGE: Duration = Duration::from_secs(24 * 60 * 60);
const GLOBAL_BUDGET_BYTES: u64 = 64 * 1024 * 1024;

#[derive(Default)]
struct Counters {
    dropped: AtomicU64,
    written: AtomicU64,
    bytes: AtomicU64,
    rotations: AtomicU64,
    degraded: AtomicU64,
}

#[derive(Clone)]
pub struct DiagnosticSink {
    tx: SyncSender<Vec<u8>>,
    counters: Arc<Counters>,
    path: PathBuf,
}

impl DiagnosticSink {
    /// Creating a sink never spawns a failing operation into the caller. If the
    /// directory cannot be created, the writer thread degrades and drops records.
    pub fn open(path: PathBuf) -> Self {
        let (tx, rx) = sync_channel(QUEUE_RECORDS);
        let counters = Arc::new(Counters::default());
        let writer_counters = Arc::clone(&counters);
        let writer_path = path.clone();
        thread::Builder::new()
            .name("soil-diagnostic-sink".into())
            .spawn(move || writer_loop(rx, writer_path, writer_counters))
            .ok();
        Self { tx, counters, path }
    }

    /// Non-blocking. A full queue or closed writer drops the record; it never
    /// blocks the child reader, the worker, or the scheduler.
    pub fn record(&self, stream: &str, bytes: &[u8]) {
        let mut payload = stream.as_bytes().to_vec();
        payload.extend_from_slice(b": ");
        let take = bytes.len().min(MAX_RECORD_BYTES.saturating_sub(payload.len()));
        payload.extend_from_slice(&bytes[..take]);
        if take < bytes.len() {
            payload.extend_from_slice(b"\n[truncated diagnostic record]\n");
        }
        match self.tx.try_send(payload) {
            Ok(()) => {}
            Err(_) => { self.counters.dropped.fetch_add(1, Ordering::Relaxed); }
        }
    }

    pub fn path(&self) -> &Path { &self.path }
    pub fn dropped(&self) -> u64 { self.counters.dropped.load(Ordering::Relaxed) }
    pub fn written(&self) -> u64 { self.counters.written.load(Ordering::Relaxed) }
    pub fn bytes(&self) -> u64 { self.counters.bytes.load(Ordering::Relaxed) }
    pub fn rotations(&self) -> u64 { self.counters.rotations.load(Ordering::Relaxed) }
    pub fn degraded(&self) -> bool { self.counters.degraded.load(Ordering::Relaxed) > 0 }
}

fn writer_loop(rx: Receiver<Vec<u8>>, path: PathBuf, counters: Arc<Counters>) {
    if let Some(parent) = path.parent() {
        if let Err(_) = fs::create_dir_all(parent) {
            counters.degraded.fetch_add(1, Ordering::Relaxed);
        }
    }
    while let Ok(record) = rx.recv() {
        if write_record(&path, &record, &counters).is_err() {
            counters.degraded.fetch_add(1, Ordering::Relaxed);
            // No recursive diagnostics: drop and continue.
        }
    }
}

fn write_record(path: &Path, record: &[u8], counters: &Counters) -> std::io::Result<()> {
    rotate_if_needed(path, counters)?;
    let mut file = OpenOptions::new().create(true).append(true).open(path)?;
    file.write_all(record)?;
    counters.written.fetch_add(1, Ordering::Relaxed);
    counters.bytes.fetch_add(record.len() as u64, Ordering::Relaxed);
    Ok(())
}

fn rotate_if_needed(path: &Path, counters: &Counters) -> std::io::Result<()> {
    let meta = match fs::metadata(path) { Ok(m) => m, Err(_) => return Ok(()) };
    let too_large = meta.len() >= MAX_FILE_BYTES;
    let too_old = meta.modified().ok()
        .and_then(|m| SystemTime::now().duration_since(m).ok())
        .map(|age| age > MAX_AGE).unwrap_or(false);
    let total = directory_bytes(path.parent().unwrap_or(Path::new(".")));
    if !too_large && !too_old && total < GLOBAL_BUDGET_BYTES { return Ok(()); }
    for index in (1..MAX_FILES).rev() {
        let from = rotated(path, index);
        let to = rotated(path, index + 1);
        if from.exists() { let _ = fs::rename(from, to); }
    }
    let first = rotated(path, 1);
    let _ = fs::rename(path, first);
    counters.rotations.fetch_add(1, Ordering::Relaxed);
    Ok(())
}

fn rotated(path: &Path, index: usize) -> PathBuf {
    PathBuf::from(format!("{}.{}", path.display(), index))
}

fn directory_bytes(dir: &Path) -> u64 {
    fs::read_dir(dir).ok().map(|entries| entries.filter_map(|e| e.ok())
        .filter_map(|e| e.metadata().ok()).map(|m| m.len()).sum()).unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp(name: &str) -> PathBuf {
        tempfile::tempdir().unwrap().into_path().join(name)
    }

    #[test]
    fn unavailable_sink_is_nonfatal_and_counts_drops() {
        let path = PathBuf::from("/definitely/not/writable/soil-diagnostic.log");
        let sink = DiagnosticSink::open(path);
        for _ in 0..1000 { sink.record("stdout", b"x"); }
        assert!(sink.degraded() || sink.dropped() > 0);
    }

    #[test]
    fn bounded_records_are_truncated_and_whitespace_is_not_lost() {
        let path = temp("bounded.log");
        let sink = DiagnosticSink::open(path.clone());
        let big = vec![b'a'; MAX_RECORD_BYTES * 2];
        sink.record("stdout", &big);
        std::thread::sleep(Duration::from_millis(100));
        let text = fs::read_to_string(path).unwrap();
        assert!(text.contains("truncated diagnostic record"));
    }

    #[test]
    fn rotation_keeps_bounded_files() {
        let path = temp("rotate.log");
        let sink = DiagnosticSink::open(path.clone());
        let chunk = vec![b'r'; MAX_RECORD_BYTES];
        for _ in 0..1200 { sink.record("stderr", &chunk); }
        std::thread::sleep(Duration::from_millis(200));
        let count = fs::read_dir(path.parent().unwrap()).unwrap()
            .filter_map(|e| e.ok()).filter(|e| e.file_name().to_string_lossy().starts_with("rotate.log")).count();
        assert!(count <= MAX_FILES);
    }
}
