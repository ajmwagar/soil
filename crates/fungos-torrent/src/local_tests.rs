//! Local-only swarm tests. A seed speaks the same peer wire the adapter does;
//! no public tracker, DHT, route change or firewall change is involved.

use std::{
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddr, TcpListener, TcpStream},
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    thread,
    time::{Duration, Instant},
};

use sha1::{Digest, Sha1};

use crate::{
    AcquisitionManager, AcquisitionOptions, AcquisitionPhase, ContentRegistrar, DurabilityClass,
    Error, FixtureTunnel, ManagerConfig, ProtectedTransport, RegisterOutcome, SeedConfig,
    SeedRequest, SourceProvenance, StreamWindow, TransportProfile, bencode, hex, parse_magnet,
    parse_torrent,
};
use fungos_content::ContentId;

const PIECE_LENGTH: u32 = 32 * 1024;

fn payload() -> Vec<u8> {
    payload_of(100_000)
}

fn payload_of(length: usize) -> Vec<u8> {
    let mut state = 0x1234_5678u32;
    (0..length)
        .map(|_| {
            state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            (state >> 24) as u8
        })
        .collect()
}

fn torrent(payload: &[u8], name: &str) -> (Vec<u8>, [u8; 20], Vec<u8>) {
    let mut pieces = Vec::new();
    for chunk in payload.chunks(PIECE_LENGTH as usize) {
        pieces.extend_from_slice(Sha1::digest(chunk).as_slice());
    }
    let info = bencode::dict([
        (b"length".to_vec(), bencode::int(payload.len() as i64)),
        (b"name".to_vec(), bencode::bytes(name.as_bytes().to_vec())),
        (
            b"piece length".to_vec(),
            bencode::int(i64::from(PIECE_LENGTH)),
        ),
        (b"pieces".to_vec(), bencode::bytes(pieces)),
    ]);
    let info_bytes = bencode::encoded(&info);
    let info_hash: [u8; 20] = Sha1::digest(&info_bytes).into();
    let root = bencode::dict([(b"info".to_vec(), info)]);
    (bencode::encoded(&root), info_hash, info_bytes)
}

fn torrent_with_tracker(
    payload: &[u8],
    name: &str,
    announce: Option<&str>,
) -> (Vec<u8>, [u8; 20], Vec<u8>) {
    let mut pieces = Vec::new();
    for chunk in payload.chunks(PIECE_LENGTH as usize) {
        pieces.extend_from_slice(Sha1::digest(chunk).as_slice());
    }
    let info = bencode::dict([
        (b"length".to_vec(), bencode::int(payload.len() as i64)),
        (b"name".to_vec(), bencode::bytes(name.as_bytes().to_vec())),
        (
            b"piece length".to_vec(),
            bencode::int(i64::from(PIECE_LENGTH)),
        ),
        (b"pieces".to_vec(), bencode::bytes(pieces)),
    ]);
    let info_bytes = bencode::encoded(&info);
    let info_hash: [u8; 20] = Sha1::digest(&info_bytes).into();
    let mut entries = vec![(b"info".to_vec(), info)];
    if let Some(announce) = announce {
        entries.push((
            b"announce".to_vec(),
            bencode::bytes(announce.as_bytes().to_vec()),
        ));
    }
    let root = bencode::dict(entries);
    (bencode::encoded(&root), info_hash, info_bytes)
}

fn multi_torrent(
    files: &[(&str, Vec<u8>)],
    announce: Option<&str>,
) -> (Vec<u8>, [u8; 20], Vec<u8>, Vec<u8>) {
    let mut payload = Vec::new();
    let mut file_entries = Vec::new();
    for (path, bytes) in files {
        payload.extend_from_slice(bytes);
        let components = path
            .split('/')
            .map(|component| bencode::Spanned {
                value: bencode::bytes(component.as_bytes().to_vec()),
                start: 0,
                end: 0,
            })
            .collect();
        file_entries.push(bencode::Spanned {
            value: bencode::dict([
                (b"length".to_vec(), bencode::int(bytes.len() as i64)),
                (b"path".to_vec(), bencode::Value::List(components)),
            ]),
            start: 0,
            end: 0,
        });
    }
    let mut pieces = Vec::new();
    for chunk in payload.chunks(PIECE_LENGTH as usize) {
        pieces.extend_from_slice(Sha1::digest(chunk).as_slice());
    }
    let info = bencode::dict([
        (b"files".to_vec(), bencode::Value::List(file_entries)),
        (b"name".to_vec(), bencode::bytes(b"bundle".to_vec())),
        (
            b"piece length".to_vec(),
            bencode::int(i64::from(PIECE_LENGTH)),
        ),
        (b"pieces".to_vec(), bencode::bytes(pieces)),
    ]);
    let info_bytes = bencode::encoded(&info);
    let info_hash: [u8; 20] = Sha1::digest(&info_bytes).into();
    let mut entries = vec![(b"info".to_vec(), info)];
    if let Some(announce) = announce {
        entries.push((
            b"announce".to_vec(),
            bencode::bytes(announce.as_bytes().to_vec()),
        ));
    }
    let root = bencode::dict(entries);
    (bencode::encoded(&root), info_hash, info_bytes, payload)
}

fn compact_peer(addr: SocketAddr) -> Vec<u8> {
    match addr.ip() {
        std::net::IpAddr::V4(ip) => {
            let mut bytes = ip.octets().to_vec();
            bytes.extend_from_slice(&addr.port().to_be_bytes());
            bytes
        }
        std::net::IpAddr::V6(ip) => {
            let mut bytes = ip.octets().to_vec();
            bytes.extend_from_slice(&addr.port().to_be_bytes());
            bytes
        }
    }
}

struct HttpTracker {
    url: String,
    requests: Arc<Mutex<Vec<String>>>,
    events: Arc<Mutex<Vec<String>>>,
    stop: Arc<AtomicBool>,
    handle: Option<thread::JoinHandle<()>>,
}

impl HttpTracker {
    fn start(peer: SocketAddr) -> Self {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        listener.set_nonblocking(true).unwrap();
        let addr = listener.local_addr().unwrap();
        let requests = Arc::new(Mutex::new(Vec::new()));
        let events = Arc::new(Mutex::new(Vec::new()));
        let stop = Arc::new(AtomicBool::new(false));
        let requests_thread = Arc::clone(&requests);
        let events_thread = Arc::clone(&events);
        let stop_thread = Arc::clone(&stop);
        let handle = thread::spawn(move || {
            while !stop_thread.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((mut stream, _)) => {
                        let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
                        let mut request = Vec::new();
                        let mut buffer = [0u8; 1024];
                        loop {
                            match stream.read(&mut buffer) {
                                Ok(0) => break,
                                Ok(read) => {
                                    request.extend_from_slice(&buffer[..read]);
                                    if request.windows(4).any(|window| window == b"\r\n\r\n") {
                                        break;
                                    }
                                }
                                Err(_) => break,
                            }
                        }
                        let text = String::from_utf8_lossy(&request).into_owned();
                        requests_thread.lock().unwrap().push(text.clone());
                        if let Some(event) = text
                            .split_whitespace()
                            .nth(1)
                            .and_then(|path| path.split("event=").nth(1))
                            .map(|value| value.split('&').next().unwrap_or("").to_owned())
                        {
                            events_thread.lock().unwrap().push(event);
                        }
                        let body = bencode::encoded(&bencode::dict([
                            (b"interval".to_vec(), bencode::int(1800)),
                            (b"complete".to_vec(), bencode::int(1)),
                            (b"incomplete".to_vec(), bencode::int(0)),
                            (b"peers".to_vec(), bencode::bytes(compact_peer(peer))),
                        ]));
                        let header = format!(
                            "HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                            body.len()
                        );
                        let _ = stream.write_all(header.as_bytes());
                        let _ = stream.write_all(&body);
                        let _ = stream.flush();
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        thread::sleep(Duration::from_millis(2));
                    }
                    Err(_) => break,
                }
            }
        });
        Self {
            url: format!("http://127.0.0.1:{}/announce", addr.port()),
            requests,
            events,
            stop,
            handle: Some(handle),
        }
    }
}

impl Drop for HttpTracker {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(handle) = self.handle.take() {
            let _ = handle.join();
        }
    }
}

struct UdpTracker {
    url: String,
    events: Arc<Mutex<Vec<String>>>,
    stop: Arc<AtomicBool>,
    handle: Option<thread::JoinHandle<()>>,
}

impl UdpTracker {
    fn start(peer: SocketAddr) -> Self {
        let socket = std::net::UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        socket.set_nonblocking(true).unwrap();
        let addr = socket.local_addr().unwrap();
        let events = Arc::new(Mutex::new(Vec::new()));
        let stop = Arc::new(AtomicBool::new(false));
        let events_thread = Arc::clone(&events);
        let stop_thread = Arc::clone(&stop);
        let handle = thread::spawn(move || {
            let mut buffer = [0u8; 2048];
            while !stop_thread.load(Ordering::SeqCst) {
                match socket.recv_from(&mut buffer) {
                    Ok((read, from)) => {
                        if read == 16
                            && u64::from_be_bytes(buffer[0..8].try_into().unwrap()) == 0x41727101980
                            && u32::from_be_bytes(buffer[8..12].try_into().unwrap()) == 0
                        {
                            let tx = &buffer[12..16];
                            let mut response = Vec::with_capacity(16);
                            response.extend_from_slice(&0u32.to_be_bytes());
                            response.extend_from_slice(tx);
                            response.extend_from_slice(&0x1122_3344_5566_7788u64.to_be_bytes());
                            let _ = socket.send_to(&response, from);
                        } else if read >= 98
                            && u32::from_be_bytes(buffer[8..12].try_into().unwrap()) == 1
                        {
                            let tx = &buffer[12..16];
                            let event_code = u32::from_be_bytes(buffer[80..84].try_into().unwrap());
                            let event = match event_code {
                                1 => "completed",
                                2 => "started",
                                3 => "stopped",
                                _ => "none",
                            };
                            events_thread.lock().unwrap().push(event.to_owned());
                            let mut response = Vec::new();
                            response.extend_from_slice(&1u32.to_be_bytes());
                            response.extend_from_slice(tx);
                            response.extend_from_slice(&1800u32.to_be_bytes());
                            response.extend_from_slice(&0u32.to_be_bytes());
                            response.extend_from_slice(&1u32.to_be_bytes());
                            response.extend_from_slice(&compact_peer(peer));
                            let _ = socket.send_to(&response, from);
                        }
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        thread::sleep(Duration::from_millis(2));
                    }
                    Err(_) => break,
                }
            }
        });
        Self {
            url: format!("udp://127.0.0.1:{}", addr.port()),
            events,
            stop,
            handle: Some(handle),
        }
    }
}

impl Drop for UdpTracker {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(handle) = self.handle.take() {
            let _ = handle.join();
        }
    }
}

#[derive(Clone)]
struct Seed {
    addr: SocketAddr,
    stop: Arc<AtomicBool>,
    accepts: Arc<AtomicUsize>,
    handle: Arc<Mutex<Option<thread::JoinHandle<()>>>>,
}

impl Seed {
    fn start(payload: Vec<u8>, info_bytes: Vec<u8>, piece_delay: Duration) -> Self {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        listener.set_nonblocking(true).unwrap();
        let addr = listener.local_addr().unwrap();
        let stop = Arc::new(AtomicBool::new(false));
        let accepts = Arc::new(AtomicUsize::new(0));
        let stop_for_thread = Arc::clone(&stop);
        let accepts_for_thread = Arc::clone(&accepts);
        let payload = Arc::new(payload);
        let info_bytes = Arc::new(info_bytes);
        let handle = thread::spawn(move || {
            while !stop_for_thread.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((stream, _)) => {
                        accepts_for_thread.fetch_add(1, Ordering::SeqCst);
                        let payload = Arc::clone(&payload);
                        let info_bytes = Arc::clone(&info_bytes);
                        thread::spawn(move || {
                            let _ = serve(stream, payload, info_bytes, piece_delay);
                        });
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        thread::sleep(Duration::from_millis(2));
                    }
                    Err(_) => break,
                }
            }
        });
        Self {
            addr,
            stop,
            accepts,
            handle: Arc::new(Mutex::new(Some(handle))),
        }
    }
}

impl Drop for Seed {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(handle) = self.handle.lock().unwrap().take() {
            let _ = handle.join();
        }
    }
}

fn serve(
    mut stream: TcpStream,
    payload: Arc<Vec<u8>>,
    info_bytes: Arc<Vec<u8>>,
    piece_delay: Duration,
) -> std::io::Result<()> {
    stream.set_read_timeout(Some(Duration::from_secs(5)))?;
    stream.set_write_timeout(Some(Duration::from_secs(5)))?;
    let mut handshake = [0u8; 68];
    stream.read_exact(&mut handshake)?;
    if handshake[0] != 19 || &handshake[1..20] != b"BitTorrent protocol" {
        return Ok(());
    }
    let info_hash = &handshake[28..48];
    let mut response = Vec::with_capacity(68);
    response.push(19);
    response.extend_from_slice(b"BitTorrent protocol");
    let mut reserved = [0u8; 8];
    reserved[5] = 0x10;
    response.extend_from_slice(&reserved);
    response.extend_from_slice(info_hash);
    response.extend_from_slice(b"-SEED01-000000000000");
    stream.write_all(&response)?;
    let piece_count = payload.len().div_ceil(PIECE_LENGTH as usize);
    let mut bitfield = vec![0u8; piece_count.div_ceil(8)];
    for index in 0..piece_count {
        bitfield[index / 8] |= 0x80 >> (index % 8);
    }
    send(&mut stream, 5, &bitfield)?;
    loop {
        let Some((id, body)) = read_frame(&mut stream)? else {
            return Ok(());
        };
        match id {
            0 => {}
            2 => send(&mut stream, 1, &[])?,
            6 if body.len() >= 12 => {
                let index = u32::from_be_bytes([body[0], body[1], body[2], body[3]]) as usize;
                let begin = u32::from_be_bytes([body[4], body[5], body[6], body[7]]) as usize;
                let length = u32::from_be_bytes([body[8], body[9], body[10], body[11]]) as usize;
                if piece_delay > Duration::ZERO {
                    thread::sleep(piece_delay);
                }
                let offset = index * PIECE_LENGTH as usize + begin;
                let end = (offset + length).min(payload.len());
                let mut response = Vec::with_capacity(8 + end.saturating_sub(offset));
                response.extend_from_slice(&(index as u32).to_be_bytes());
                response.extend_from_slice(&(begin as u32).to_be_bytes());
                response.extend_from_slice(&payload[offset..end]);
                send(&mut stream, 7, &response)?;
            }
            20 if !body.is_empty() => {
                let extension = body[0];
                if extension == 0 {
                    let reply = bencode::dict([
                        (
                            b"m".to_vec(),
                            bencode::dict([(b"ut_metadata".to_vec(), bencode::int(1))]),
                        ),
                        (
                            b"metadata_size".to_vec(),
                            bencode::int(info_bytes.len() as i64),
                        ),
                    ]);
                    let mut payload = vec![0u8];
                    payload.extend_from_slice(&bencode::encoded(&reply));
                    send(&mut stream, 20, &payload)?;
                } else if extension == 1 {
                    let (request, _) = bencode::parse_prefix(&body[1..]).unwrap();
                    let piece = request
                        .get(b"piece")
                        .and_then(|value| value.as_int())
                        .unwrap_or(0) as usize;
                    let offset = piece * 16 * 1024;
                    let end = (offset + 16 * 1024).min(info_bytes.len());
                    let header = bencode::dict([
                        (b"msg_type".to_vec(), bencode::int(1)),
                        (b"piece".to_vec(), bencode::int(piece as i64)),
                        (
                            b"total_size".to_vec(),
                            bencode::int(info_bytes.len() as i64),
                        ),
                    ]);
                    let mut response = vec![1u8];
                    response.extend_from_slice(&bencode::encoded(&header));
                    response.extend_from_slice(&info_bytes[offset..end]);
                    send(&mut stream, 20, &response)?;
                }
            }
            _ => {}
        }
    }
}

fn send(stream: &mut TcpStream, id: u8, payload: &[u8]) -> std::io::Result<()> {
    let mut frame = Vec::with_capacity(payload.len() + 5);
    frame.extend_from_slice(&((payload.len() + 1) as u32).to_be_bytes());
    frame.push(id);
    frame.extend_from_slice(payload);
    stream.write_all(&frame)
}

fn read_frame(stream: &mut TcpStream) -> std::io::Result<Option<(u8, Vec<u8>)>> {
    let mut length = [0u8; 4];
    if stream.read_exact(&mut length).is_err() {
        return Ok(None);
    }
    let length = u32::from_be_bytes(length) as usize;
    if length == 0 {
        return Ok(Some((255, Vec::new())));
    }
    let mut body = vec![0u8; length];
    stream.read_exact(&mut body)?;
    Ok(Some((body[0], body[1..].to_vec())))
}

type RecordedRegistration = (String, Vec<u8>, ContentId, SourceProvenance);

#[derive(Clone, Default)]
struct RecordingRegistrar {
    records: Arc<Mutex<Vec<RecordedRegistration>>>,
}

impl ContentRegistrar for RecordingRegistrar {
    fn register(
        &self,
        path: &str,
        staged_file: &std::path::Path,
        content_id: &ContentId,
        _media_type: &str,
        provenance: &SourceProvenance,
    ) -> Result<RegisterOutcome, Error> {
        let bytes = std::fs::read(staged_file)?;
        assert_eq!(&ContentId::from_bytes(&bytes), content_id);
        self.records.lock().unwrap().push((
            path.to_owned(),
            bytes,
            content_id.clone(),
            provenance.clone(),
        ));
        Ok(RegisterOutcome {
            path: path.to_owned(),
            content_id: content_id.clone(),
        })
    }
}

fn manager(staging: &std::path::Path, registrar: RecordingRegistrar) -> AcquisitionManager {
    let mut config = ManagerConfig::new(staging);
    config.max_active = 1;
    config.registrar = Arc::new(registrar);
    AcquisitionManager::new(config)
}

fn wait_for_downloaded(manager: &AcquisitionManager, id: &str, timeout: Duration) {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        let status = manager.status(id).unwrap();
        if status.downloaded_bytes > 0 {
            return;
        }
        thread::sleep(Duration::from_millis(5));
    }
    panic!("job {id} never verified a piece");
}

fn wait_for(
    manager: &AcquisitionManager,
    id: &str,
    predicate: impl Fn(AcquisitionPhase) -> bool,
    timeout: Duration,
) {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if predicate(manager.status(id).unwrap().phase) {
            return;
        }
        thread::sleep(Duration::from_millis(5));
    }
    panic!("job {id} stayed {:?}", manager.status(id).unwrap().phase);
}

#[test]
fn torrent_download_verifies_and_registers() {
    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "payload.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let options = AcquisitionOptions::new("/library/payload.bin")
        .with_peer(seed.addr)
        .with_license("CC0-1.0");
    let id = manager.add_torrent(&torrent_bytes, options).unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(status.content_id, Some(ContentId::from_bytes(&payload)));
    assert_eq!(status.verified_pieces, status.piece_count);
    let records = registrar.records.lock().unwrap();
    assert_eq!(records.len(), 1);
    assert_eq!(records[0].1, payload);
    assert_eq!(records[0].0, "/library/payload.bin");
    assert_eq!(records[0].3.license.as_deref(), Some("CC0-1.0"));
    assert_eq!(records[0].3.durability, DurabilityClass::D1);
}

#[test]
fn magnet_download_uses_peer_metadata_exchange() {
    let payload = payload();
    let (torrent_bytes, info_hash, info_bytes) = torrent(&payload, "magnet.bin");
    let meta = parse_torrent(&torrent_bytes).unwrap();
    assert_eq!(meta.info_hash, info_hash);
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    let uri = format!(
        "magnet:?xt=urn:btih:{}&dn=magnet.bin&x.pe={}",
        hex::encode(&info_hash),
        seed.addr
    );
    let parsed = parse_magnet(&uri).unwrap();
    assert_eq!(parsed.info_hash, info_hash);
    assert_eq!(parsed.peers, vec![seed.addr]);
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_magnet(&uri, AcquisitionOptions::new("/library/magnet.bin"))
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(status.content_id, Some(ContentId::from_bytes(&payload)));
    assert_eq!(registrar.records.lock().unwrap().len(), 1);
}

#[test]
fn pause_keeps_verified_pieces_and_resume_finishes() {
    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "pause.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::from_millis(15));
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/pause.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    wait_for_downloaded(&manager, &id, Duration::from_secs(2));
    manager.pause(&id).unwrap();
    let paused = manager.wait(&id, Duration::from_secs(5)).unwrap();
    assert_eq!(paused.phase, AcquisitionPhase::Paused);
    assert!(paused.downloaded_bytes > 0);
    let state = paused.provenance.partial_state.as_ref().unwrap();
    assert!(state.is_file(), "partial state should be journaled");
    let verified_before = paused.verified_pieces;

    manager.resume(&id).unwrap();
    let complete = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(complete.phase, AcquisitionPhase::Complete, "{complete:?}");
    assert_eq!(complete.verified_pieces, complete.piece_count);
    assert!(complete.verified_pieces >= verified_before);
}

#[test]
fn cancel_removes_partial_staging() {
    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "cancel.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::from_millis(30));
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/cancel.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    wait_for_downloaded(&manager, &id, Duration::from_secs(2));
    manager.cancel(&id).unwrap();
    let cancelled = manager.wait(&id, Duration::from_secs(5)).unwrap();
    assert_eq!(cancelled.phase, AcquisitionPhase::Cancelled);
    assert!(registrar.records.lock().unwrap().is_empty());
    assert!(!root.join(&id).exists(), "cancel should remove staging dir");
}

#[test]
fn active_jobs_are_bounded() {
    let first = payload();
    let second: Vec<u8> = payload().into_iter().rev().collect();
    let (first_bytes, _first_hash, first_info) = torrent(&first, "first.bin");
    let (second_bytes, _second_hash, _second_info) = torrent(&second, "second.bin");
    let seed = Seed::start(first.clone(), first_info, Duration::from_millis(20));
    // A second seed is not needed for the second job: it stays queued while the
    // first job holds the only slot.
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar);
    let first_id = manager
        .add_torrent(
            &first_bytes,
            AcquisitionOptions::new("/library/first.bin").with_peer(seed.addr),
        )
        .unwrap();
    let second_id = manager
        .add_torrent(
            &second_bytes,
            AcquisitionOptions::new("/library/second.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start(&first_id).unwrap();
    assert!(matches!(
        manager.start(&second_id),
        Err(Error::Capacity { max_active: 1 })
    ));
    assert_eq!(
        manager.status(&second_id).unwrap().phase,
        AcquisitionPhase::Queued
    );
    let first_status = manager.wait(&first_id, Duration::from_secs(10)).unwrap();
    assert_eq!(first_status.phase, AcquisitionPhase::Complete);
    // The second job stayed queued for the whole first download; it was never
    // started concurrently despite being ready.
    assert_eq!(
        manager.status(&second_id).unwrap().phase,
        AcquisitionPhase::Queued
    );
}

#[test]
fn protected_profile_fails_closed_when_tunnel_is_absent() {
    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "vpn.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    let protected = ProtectedTransport {
        interface: "fixturewg0".into(),
        bind_address: Ipv4Addr::LOCALHOST.into(),
        label: "fixture-vpn".into(),
    };
    let fixture = FixtureTunnel::new(protected.clone());
    fixture.lose();
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.transport = TransportProfile::Protected(protected);
    config.tunnel_probe = Arc::new(fixture);
    config.registrar = Arc::new(registrar.clone());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/vpn.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(5)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Failed);
    assert!(status.detail.unwrap().contains("protected transport"));
    assert_eq!(seed.accepts.load(Ordering::SeqCst), 0);
    assert!(registrar.records.lock().unwrap().is_empty());
    assert!(!root.join(&id).join("vpn.bin").exists());
}

#[test]
fn protected_profile_downloads_when_fixture_tunnel_is_up() {
    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "vpn-up.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    let protected = ProtectedTransport {
        interface: "fixturewg0".into(),
        bind_address: Ipv4Addr::LOCALHOST.into(),
        label: "fixture-vpn".into(),
    };
    let fixture = FixtureTunnel::new(protected.clone());
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.transport = TransportProfile::Protected(protected);
    config.tunnel_probe = Arc::new(fixture);
    config.registrar = Arc::new(registrar.clone());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/vpn-up.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(registrar.records.lock().unwrap().len(), 1);
}

#[test]
fn protected_profile_stops_when_tunnel_is_lost_mid_download() {
    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "vpn-loss.bin");
    let seed = Seed::start(payload, info_bytes, Duration::from_millis(30));
    let protected = ProtectedTransport {
        interface: "fixturewg0".into(),
        bind_address: Ipv4Addr::LOCALHOST.into(),
        label: "fixture-vpn".into(),
    };
    let fixture = FixtureTunnel::new(protected.clone());
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.transport = TransportProfile::Protected(protected);
    config.tunnel_probe = Arc::new(fixture.clone());
    config.registrar = Arc::new(registrar.clone());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/vpn-loss.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    wait_for(
        &manager,
        &id,
        |phase| phase == AcquisitionPhase::Downloading,
        Duration::from_secs(2),
    );
    thread::sleep(Duration::from_millis(40));
    fixture.lose();
    let status = manager.wait(&id, Duration::from_secs(5)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Failed);
    assert!(status.detail.unwrap().contains("protected transport"));
    assert!(status.downloaded_bytes < status.total_bytes);
    assert!(registrar.records.lock().unwrap().is_empty());
    assert!(seed.accepts.load(Ordering::SeqCst) >= 1);
}

#[test]
fn http_tracker_announces_started_and_completed() {
    let payload = payload();
    let seed = Seed::start(
        payload.clone(),
        {
            let (_, _, info) = torrent_with_tracker(&payload, "tracked-http.bin", None);
            info
        },
        Duration::ZERO,
    );
    let tracker = HttpTracker::start(seed.addr);
    let (torrent_bytes, _hash, _info) =
        torrent_with_tracker(&payload, "tracked-http.bin", Some(&tracker.url));
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/tracked-http.bin"),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(registrar.records.lock().unwrap().len(), 1);
    let events = tracker.events.lock().unwrap();
    assert!(events.contains(&"started".to_owned()), "{events:?}");
    assert!(events.contains(&"completed".to_owned()), "{events:?}");
    let requests = tracker.requests.lock().unwrap();
    assert!(requests[0].contains("compact=1"));
    assert!(requests[0].contains("info_hash=%"));
}

#[test]
fn udp_tracker_announces_started_and_completed() {
    let payload = payload();
    let (_, _, info) = torrent_with_tracker(&payload, "tracked-udp.bin", None);
    let seed = Seed::start(payload.clone(), info, Duration::ZERO);
    let tracker = UdpTracker::start(seed.addr);
    let (torrent_bytes, _hash, _info) =
        torrent_with_tracker(&payload, "tracked-udp.bin", Some(&tracker.url));
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/tracked-udp.bin"),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(registrar.records.lock().unwrap().len(), 1);
    let events = tracker.events.lock().unwrap();
    assert!(events.contains(&"started".to_owned()), "{events:?}");
    assert!(events.contains(&"completed".to_owned()), "{events:?}");
}

#[test]
fn protected_tracker_fails_closed_when_tunnel_is_lost() {
    let payload = payload();
    let (_, _, info) = torrent_with_tracker(&payload, "protected-tracker.bin", None);
    let seed = Seed::start(payload.clone(), info, Duration::ZERO);
    let tracker = HttpTracker::start(seed.addr);
    let (torrent_bytes, _hash, _info) =
        torrent_with_tracker(&payload, "protected-tracker.bin", Some(&tracker.url));
    let protected = ProtectedTransport {
        interface: "fixturewg0".into(),
        bind_address: Ipv4Addr::LOCALHOST.into(),
        label: "fixture-vpn".into(),
    };
    let fixture = FixtureTunnel::new(protected.clone());
    fixture.lose();
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.transport = TransportProfile::Protected(protected);
    config.tunnel_probe = Arc::new(fixture);
    config.registrar = Arc::new(registrar.clone());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/protected-tracker.bin"),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(5)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Failed);
    assert!(tracker.requests.lock().unwrap().is_empty());
    assert_eq!(seed.accepts.load(Ordering::SeqCst), 0);
    assert!(registrar.records.lock().unwrap().is_empty());
}

#[test]
fn multi_file_torrent_maps_pieces_and_registers_safe_paths() {
    let whole = payload();
    let split = 40_000;
    let files = vec![
        ("dir/a.bin", whole[..split].to_vec()),
        ("b.bin", whole[split..].to_vec()),
    ];
    let (torrent_bytes, _hash, info_bytes, concatenated) = multi_torrent(&files, None);
    assert_eq!(concatenated, whole);
    let seed = Seed::start(concatenated.clone(), info_bytes, Duration::ZERO);
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/multi").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(
        status.content_id,
        Some(ContentId::from_bytes(&concatenated))
    );
    assert_eq!(status.files.len(), 2);
    assert_eq!(status.files[0].path, "/library/multi/dir/a.bin");
    assert_eq!(status.files[1].path, "/library/multi/b.bin");
    assert_eq!(
        status.files[0].content_id,
        ContentId::from_bytes(&files[0].1)
    );
    assert_eq!(
        status.files[1].content_id,
        ContentId::from_bytes(&files[1].1)
    );
    let records = registrar.records.lock().unwrap();
    assert_eq!(records.len(), 2);
    assert_eq!(records[0].0, "/library/multi/dir/a.bin");
    assert_eq!(records[0].1, files[0].1);
    assert_eq!(records[1].0, "/library/multi/b.bin");
    assert_eq!(records[1].1, files[1].1);
}

#[test]
fn unsafe_multi_file_path_is_rejected_before_download() {
    let files = vec![bencode::Spanned {
        value: bencode::dict([
            (b"length".to_vec(), bencode::int(1)),
            (
                b"path".to_vec(),
                bencode::Value::List(vec![bencode::Spanned {
                    value: bencode::bytes(b"..".to_vec()),
                    start: 0,
                    end: 0,
                }]),
            ),
        ]),
        start: 0,
        end: 0,
    }];
    let info = bencode::dict([
        (b"files".to_vec(), bencode::Value::List(files)),
        (b"name".to_vec(), bencode::bytes(b"bad".to_vec())),
        (b"piece length".to_vec(), bencode::int(1)),
        (b"pieces".to_vec(), bencode::bytes(vec![0u8; 20])),
    ]);
    let root = bencode::dict([(b"info".to_vec(), info)]);
    let bytes = bencode::encoded(&root);
    let manager = manager(&tempdir(), RecordingRegistrar::default());
    let error = manager
        .add_torrent(&bytes, AcquisitionOptions::new("/library/bad"))
        .unwrap_err();
    assert!(matches!(error, Error::InvalidTorrent(_)), "{error:?}");
}

#[test]
fn cancel_announces_stopped_to_tracker() {
    let payload = payload();
    let (_, _, info) = torrent_with_tracker(&payload, "stopped.bin", None);
    let seed = Seed::start(payload.clone(), info, Duration::from_millis(30));
    let tracker = HttpTracker::start(seed.addr);
    let (torrent_bytes, _hash, _info) =
        torrent_with_tracker(&payload, "stopped.bin", Some(&tracker.url));
    let root = tempdir();
    let manager = manager(&root, RecordingRegistrar::default());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/stopped.bin"),
        )
        .unwrap();
    manager.start_pending().unwrap();
    wait_for_downloaded(&manager, &id, Duration::from_secs(2));
    manager.cancel(&id).unwrap();
    let status = manager.wait(&id, Duration::from_secs(5)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Cancelled);
    let events = tracker.events.lock().unwrap();
    assert!(events.contains(&"started".to_owned()), "{events:?}");
    assert!(events.contains(&"stopped".to_owned()), "{events:?}");
}

#[test]
fn protected_udp_tracker_fails_closed_when_tunnel_is_lost() {
    let payload = payload();
    let (_, _, info) = torrent_with_tracker(&payload, "protected-udp.bin", None);
    let seed = Seed::start(payload.clone(), info, Duration::ZERO);
    let tracker = UdpTracker::start(seed.addr);
    let (torrent_bytes, _hash, _info) =
        torrent_with_tracker(&payload, "protected-udp.bin", Some(&tracker.url));
    let protected = ProtectedTransport {
        interface: "fixturewg0".into(),
        bind_address: Ipv4Addr::LOCALHOST.into(),
        label: "fixture-vpn".into(),
    };
    let fixture = FixtureTunnel::new(protected.clone());
    fixture.lose();
    let root = tempdir();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.transport = TransportProfile::Protected(protected);
    config.tunnel_probe = Arc::new(fixture);
    config.registrar = Arc::new(RecordingRegistrar::default());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/protected-udp.bin"),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(5)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Failed);
    assert!(tracker.events.lock().unwrap().is_empty());
    assert_eq!(seed.accepts.load(Ordering::SeqCst), 0);
}

#[test]
fn protected_http_tracker_discovers_peer_when_tunnel_is_up() {
    let payload = payload();
    let (_, _, info) = torrent_with_tracker(&payload, "protected-up.bin", None);
    let seed = Seed::start(payload.clone(), info, Duration::ZERO);
    let tracker = HttpTracker::start(seed.addr);
    let (torrent_bytes, _hash, _info) =
        torrent_with_tracker(&payload, "protected-up.bin", Some(&tracker.url));
    let protected = ProtectedTransport {
        interface: "fixturewg0".into(),
        bind_address: Ipv4Addr::LOCALHOST.into(),
        label: "fixture-vpn".into(),
    };
    let fixture = FixtureTunnel::new(protected.clone());
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.transport = TransportProfile::Protected(protected);
    config.tunnel_probe = Arc::new(fixture);
    config.registrar = Arc::new(registrar.clone());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/protected-up.bin"),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(registrar.records.lock().unwrap().len(), 1);
    assert!(
        tracker
            .events
            .lock()
            .unwrap()
            .contains(&"started".to_owned())
    );
}

#[test]
fn persistent_queue_survives_restart_with_pause_resume_and_dedupe() {
    let payload = payload();
    let (torrent_bytes, info_hash, info_bytes) = torrent(&payload, "persist.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::from_millis(15));
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.registrar = Arc::new(registrar.clone());
    let options = AcquisitionOptions::new("/library/persist.bin")
        .with_peer(seed.addr)
        .with_durability(DurabilityClass::D2)
        .with_transport(TransportProfile::Direct);
    let id = {
        let manager = AcquisitionManager::new(config.clone());
        let id = manager.add_torrent(&torrent_bytes, options).unwrap();
        manager.start_pending().unwrap();
        wait_for_downloaded(&manager, &id, Duration::from_secs(2));
        manager.pause(&id).unwrap();
        let paused = manager.wait(&id, Duration::from_secs(5)).unwrap();
        assert_eq!(paused.phase, AcquisitionPhase::Paused);
        assert_eq!(paused.provenance.durability, DurabilityClass::D2);
        assert!(paused.provenance.transport_profile.contains("direct"));
        assert!(paused.downloaded_bytes > 0);
        id
    };
    // A fresh process sees the same queued record and dedupes by infohash.
    let restored = AcquisitionManager::new(config.clone());
    let status = restored.status(&id).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Paused);
    assert_eq!(status.provenance.durability, DurabilityClass::D2);
    let duplicate = restored
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/other.bin"),
        )
        .unwrap_err();
    assert!(
        matches!(duplicate, Error::AlreadyExists(ref existing) if existing == &hex::encode(&info_hash))
    );
    restored.resume(&id).unwrap();
    let complete = restored.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(complete.phase, AcquisitionPhase::Complete, "{complete:?}");
    assert_eq!(complete.content_id, Some(ContentId::from_bytes(&payload)));
    assert_eq!(registrar.records.lock().unwrap().len(), 1);
    // A third process still dedupes the completed infohash.
    let third = AcquisitionManager::new(config);
    assert!(third.find_by_infohash(&hex::encode(&info_hash)).is_some());
    assert!(matches!(
        third.add_magnet(
            &format!(
                "magnet:?xt=urn:btih:{}&dn=persist.bin",
                hex::encode(&info_hash)
            ),
            AcquisitionOptions::new("/library/elsewhere.bin"),
        ),
        Err(Error::AlreadyExists(_))
    ));
}

#[test]
fn per_job_profile_overrides_manager_default_and_fails_closed() {
    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "per-job-vpn.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    let protected = ProtectedTransport {
        interface: "fixturewg0".into(),
        bind_address: Ipv4Addr::LOCALHOST.into(),
        label: "fixture-vpn".into(),
    };
    let fixture = FixtureTunnel::new(protected.clone());
    fixture.lose();
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.transport = TransportProfile::Direct;
    config.tunnel_probe = Arc::new(fixture);
    config.registrar = Arc::new(registrar.clone());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/per-job-vpn.bin")
                .with_peer(seed.addr)
                .with_transport(TransportProfile::Protected(protected)),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(5)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Failed);
    assert!(status.detail.unwrap().contains("protected transport"));
    assert_eq!(seed.accepts.load(Ordering::SeqCst), 0);
    assert!(registrar.records.lock().unwrap().is_empty());
}

#[cfg(feature = "vfs")]
#[test]
fn vfs_registrar_streams_large_file_with_bounded_ingest() {
    use crate::VfsRegistrar;

    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "stream.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    let root = tempdir();
    let vfs_root = root.join("vfs");
    let staging = root.join("staging");
    let mut config = ManagerConfig::new(&staging);
    config.max_active = 1;
    // Threshold below the fixture size forces the staged-publish streaming path.
    config.registrar = Arc::new(VfsRegistrar::open_with_stream_threshold(&vfs_root, 1024).unwrap());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("library/stream.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    let mut vfs = fungos_vfs::Vfs::open(&vfs_root).unwrap();
    assert_eq!(vfs.get("library/stream.bin").unwrap(), payload);
    let entry = vfs.file("library/stream.bin").unwrap().unwrap();
    assert_eq!(entry.content_id.0, status.content_id.unwrap().to_string());
    assert_eq!(entry.hydration, fungos_vfs::Hydration::Present);
}

#[test]
fn parallel_peers_download_faster_than_single_peer() {
    // 16 pieces x 32 KiB = 512 KiB, 2 blocks per piece. Each seed delays
    // 20 ms per block on its connection, so one peer needs ~640 ms of
    // delay alone while four peers in parallel need ~160 ms.
    let payload = payload_of(16 * PIECE_LENGTH as usize);
    let run = |max_peers: usize| {
        let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "parallel.bin");
        let seeds: Vec<Seed> = (0..4)
            .map(|_| {
                Seed::start(
                    payload.clone(),
                    info_bytes.clone(),
                    Duration::from_millis(20),
                )
            })
            .collect();
        let root = tempdir();
        let registrar = RecordingRegistrar::default();
        let manager = manager(&root, registrar.clone());
        let mut options = AcquisitionOptions::new("/library/parallel.bin")
            .with_stream_window(StreamWindow::new(0, 4));
        for seed in &seeds {
            options = options.with_peer(seed.addr);
        }
        options.max_peers = max_peers;
        let id = manager.add_torrent(&torrent_bytes, options).unwrap();
        let started = Instant::now();
        manager.start_pending().unwrap();
        let mut max_peers_seen = 0usize;
        let status = loop {
            let status = manager.status(&id).unwrap();
            max_peers_seen = max_peers_seen.max(status.peers_connected);
            if status.phase.is_terminal() {
                break status;
            }
            assert!(
                started.elapsed() < Duration::from_secs(20),
                "download stalled: {status:?}"
            );
            thread::sleep(Duration::from_millis(2));
        };
        let elapsed = started.elapsed();
        let accepts: Vec<usize> = seeds
            .iter()
            .map(|seed| seed.accepts.load(Ordering::SeqCst))
            .collect();
        assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
        assert_eq!(status.verified_pieces, 16);
        assert_eq!(status.piece_count, 16);
        assert_eq!(status.content_id, Some(ContentId::from_bytes(&payload)));
        let records = registrar.records.lock().unwrap();
        assert_eq!(records.len(), 1);
        assert_eq!(records[0].1, payload);
        drop(records);
        (elapsed, max_peers_seen, accepts)
    };

    let (single_elapsed, single_peers, _single_accepts) = run(1);
    let (parallel_elapsed, parallel_peers, parallel_accepts) = run(4);
    let rate = |elapsed: Duration| payload.len() as f64 / elapsed.as_secs_f64() / 1024.0;
    eprintln!(
        "parallel-peers harness: payload={} pieces=16 seeds=4 delay=20ms/block \
         single={single_elapsed:?} ({:.1} KiB/s, peers={single_peers}) \
         parallel={parallel_elapsed:?} ({:.1} KiB/s, peers={parallel_peers}, accepts={parallel_accepts:?})",
        payload.len(),
        rate(single_elapsed),
        rate(parallel_elapsed),
    );
    assert!(
        single_peers <= 1,
        "single-peer run saw {single_peers} peers"
    );
    assert!(
        parallel_peers > 1,
        "parallel run never saw >1 peer connected"
    );
    assert!(
        parallel_accepts.iter().all(|accepts| *accepts >= 1),
        "not every seed served: {parallel_accepts:?}"
    );
    assert!(
        parallel_elapsed < single_elapsed.mul_f64(0.6),
        "parallel {parallel_elapsed:?} not < 60% of single {single_elapsed:?}"
    );
}

#[test]
fn restored_queued_job_self_starts_via_start_pending() {
    // The daemon boots with draining=true, which calls start_pending on
    // its first loop iterations; a job restored as Queued after a restart
    // must therefore drain without any add/resume verb.
    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "restored.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.registrar = Arc::new(registrar.clone());
    let id = {
        let manager = AcquisitionManager::new(config.clone());
        manager
            .add_torrent(
                &torrent_bytes,
                AcquisitionOptions::new("/library/restored.bin").with_peer(seed.addr),
            )
            .unwrap()
        // Dropped without starting: the durable queue holds it as Queued.
    };
    let restored = AcquisitionManager::new(config);
    assert_eq!(
        restored.status(&id).unwrap().phase,
        AcquisitionPhase::Queued
    );
    assert_eq!(restored.start_pending().unwrap(), 1);
    let status = restored.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(status.content_id, Some(ContentId::from_bytes(&payload)));
}

fn tempdir() -> std::path::PathBuf {
    let path = std::env::temp_dir().join(format!(
        "fungos-torrent-test-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    std::fs::create_dir_all(&path).unwrap();
    path
}

#[cfg(feature = "vfs")]
#[test]
fn vfs_registrar_writes_a_verified_namespace_entry() {
    use crate::VfsRegistrar;

    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "vfs.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    let root = tempdir();
    let vfs_root = root.join("vfs");
    let staging = root.join("staging");
    let mut config = ManagerConfig::new(&staging);
    config.max_active = 1;
    config.registrar = Arc::new(VfsRegistrar::open(&vfs_root).unwrap());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("library/vfs.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    let mut vfs = fungos_vfs::Vfs::open(&vfs_root).unwrap();
    let stored = vfs.get("library/vfs.bin").unwrap();
    assert_eq!(stored, payload);
    assert_eq!(
        vfs.file("library/vfs.bin").unwrap().unwrap().content_id.0,
        status.content_id.unwrap().to_string()
    );
}

#[cfg(feature = "vfs")]
#[test]
fn vfs_registrar_stores_each_multi_file_path() {
    use crate::VfsRegistrar;

    let whole = payload();
    let files = vec![
        ("dir/a.bin", whole[..40_000].to_vec()),
        ("b.bin", whole[40_000..].to_vec()),
    ];
    let (torrent_bytes, _hash, info_bytes, concatenated) = multi_torrent(&files, None);
    let seed = Seed::start(concatenated.clone(), info_bytes, Duration::ZERO);
    let root = tempdir();
    let vfs_root = root.join("vfs");
    let staging = root.join("staging");
    let mut config = ManagerConfig::new(&staging);
    config.max_active = 1;
    config.registrar = Arc::new(VfsRegistrar::open(&vfs_root).unwrap());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("library/multi").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    let mut vfs = fungos_vfs::Vfs::open(&vfs_root).unwrap();
    assert_eq!(vfs.get("library/multi/dir/a.bin").unwrap(), files[0].1);
    assert_eq!(vfs.get("library/multi/b.bin").unwrap(), files[1].1);
}
// ---------------------------------------------------------------------
// BEP 19 webseed tests. A local HTTP seed serves torrent files by path
// with Range support; no clearnet, tracker or DHT is involved.
// ---------------------------------------------------------------------

fn torrent_with_url_list(
    payload: &[u8],
    name: &str,
    url_list: &str,
) -> (Vec<u8>, [u8; 20], Vec<u8>) {
    let mut pieces = Vec::new();
    for chunk in payload.chunks(PIECE_LENGTH as usize) {
        pieces.extend_from_slice(Sha1::digest(chunk).as_slice());
    }
    let info = bencode::dict([
        (b"length".to_vec(), bencode::int(payload.len() as i64)),
        (b"name".to_vec(), bencode::bytes(name.as_bytes().to_vec())),
        (
            b"piece length".to_vec(),
            bencode::int(i64::from(PIECE_LENGTH)),
        ),
        (b"pieces".to_vec(), bencode::bytes(pieces)),
    ]);
    let info_bytes = bencode::encoded(&info);
    let info_hash: [u8; 20] = Sha1::digest(&info_bytes).into();
    let root = bencode::dict([
        (b"info".to_vec(), info),
        (
            b"url-list".to_vec(),
            bencode::bytes(url_list.as_bytes().to_vec()),
        ),
    ]);
    (bencode::encoded(&root), info_hash, info_bytes)
}

fn multi_torrent_with_url_list(
    files: &[(&str, Vec<u8>)],
    url_list: &[&str],
) -> (Vec<u8>, [u8; 20], Vec<u8>) {
    let mut payload = Vec::new();
    let mut file_entries = Vec::new();
    for (path, bytes) in files {
        payload.extend_from_slice(bytes);
        let components = path
            .split('/')
            .map(|component| bencode::Spanned {
                value: bencode::bytes(component.as_bytes().to_vec()),
                start: 0,
                end: 0,
            })
            .collect();
        file_entries.push(bencode::Spanned {
            value: bencode::dict([
                (b"length".to_vec(), bencode::int(bytes.len() as i64)),
                (b"path".to_vec(), bencode::Value::List(components)),
            ]),
            start: 0,
            end: 0,
        });
    }
    let mut pieces = Vec::new();
    for chunk in payload.chunks(PIECE_LENGTH as usize) {
        pieces.extend_from_slice(Sha1::digest(chunk).as_slice());
    }
    let info = bencode::dict([
        (b"files".to_vec(), bencode::Value::List(file_entries)),
        (b"name".to_vec(), bencode::bytes(b"bundle".to_vec())),
        (
            b"piece length".to_vec(),
            bencode::int(i64::from(PIECE_LENGTH)),
        ),
        (b"pieces".to_vec(), bencode::bytes(pieces)),
    ]);
    let info_bytes = bencode::encoded(&info);
    let info_hash: [u8; 20] = Sha1::digest(&info_bytes).into();
    let seeds = url_list
        .iter()
        .map(|seed| bencode::Spanned {
            value: bencode::bytes(seed.as_bytes().to_vec()),
            start: 0,
            end: 0,
        })
        .collect();
    let root = bencode::dict([
        (b"info".to_vec(), info),
        (b"url-list".to_vec(), bencode::Value::List(seeds)),
    ]);
    (bencode::encoded(&root), info_hash, info_bytes)
}

struct HttpSeed {
    base: String,
    requests: Arc<Mutex<Vec<String>>>,
    stop: Arc<AtomicBool>,
    handle: Option<thread::JoinHandle<()>>,
}

impl HttpSeed {
    fn start(files: Vec<(String, Vec<u8>)>) -> Self {
        Self::start_mode(files, false, None)
    }

    fn start_mode(
        files: Vec<(String, Vec<u8>)>,
        corrupt: bool,
        redirect: Option<(String, String)>,
    ) -> Self {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        listener.set_nonblocking(true).unwrap();
        let addr = listener.local_addr().unwrap();
        let requests = Arc::new(Mutex::new(Vec::new()));
        let stop = Arc::new(AtomicBool::new(false));
        let requests_thread = Arc::clone(&requests);
        let stop_thread = Arc::clone(&stop);
        let files = Arc::new(files);
        let handle = thread::spawn(move || {
            while !stop_thread.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((stream, _)) => {
                        let files = Arc::clone(&files);
                        let requests = Arc::clone(&requests_thread);
                        let redirect = redirect.clone();
                        thread::spawn(move || {
                            serve_http_seed(stream, &files, &requests, corrupt, redirect, addr);
                        });
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        thread::sleep(Duration::from_millis(2));
                    }
                    Err(_) => break,
                }
            }
        });
        Self {
            base: format!("http://{addr}"),
            requests,
            stop,
            handle: Some(handle),
        }
    }

    fn request_count(&self) -> usize {
        self.requests.lock().unwrap().len()
    }
}

impl Drop for HttpSeed {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(handle) = self.handle.take() {
            let _ = handle.join();
        }
    }
}

fn serve_http_seed(
    stream: TcpStream,
    files: &[(String, Vec<u8>)],
    requests: &Mutex<Vec<String>>,
    corrupt: bool,
    redirect: Option<(String, String)>,
    addr: SocketAddr,
) {
    use std::io::{BufRead, BufReader};
    let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
    let mut reader = BufReader::new(stream);
    loop {
        let mut request_line = String::new();
        match reader.read_line(&mut request_line) {
            Ok(0) | Err(_) => return,
            Ok(_) => {}
        }
        let mut range = None;
        loop {
            let mut line = String::new();
            match reader.read_line(&mut line) {
                Ok(0) | Err(_) => return,
                Ok(_) => {}
            }
            let line = line.trim();
            if line.is_empty() {
                break;
            }
            if let Some((name, value)) = line.split_once(':')
                && name.eq_ignore_ascii_case("range")
            {
                range = Some(value.trim().to_owned());
            }
        }
        let target = request_line
            .split_whitespace()
            .nth(1)
            .unwrap_or("/")
            .split('?')
            .next()
            .unwrap_or("/")
            .to_owned();
        requests
            .lock()
            .unwrap()
            .push(format!("{target} range={range:?}"));
        let stream = reader.get_mut();
        if let Some((from, to)) = &redirect
            && let Some(rest) = target.strip_prefix(from.as_str())
        {
            let location = format!("http://{addr}{to}{rest}");
            let response = format!(
                "HTTP/1.1 302 Found\r\nLocation: {location}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            );
            let _ = stream.write_all(response.as_bytes());
            let _ = stream.flush();
            return;
        }
        let Some((_, bytes)) = files.iter().find(|(path, _)| *path == target) else {
            let _ = stream.write_all(
                b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
            );
            let _ = stream.flush();
            return;
        };
        let (start, end) = match range
            .as_deref()
            .and_then(|value| value.strip_prefix("bytes="))
            .and_then(|span| span.split_once('-'))
            .and_then(|(first, last)| {
                Some((first.parse::<usize>().ok()?, last.parse::<usize>().ok()?))
            }) {
            Some((start, end)) if end < bytes.len() && start <= end => (start, end),
            _ => {
                let _ = stream.write_all(
                    b"HTTP/1.1 416 Range Not Satisfiable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
                );
                let _ = stream.flush();
                return;
            }
        };
        let mut slice = bytes[start..=end].to_vec();
        if corrupt && !slice.is_empty() {
            slice[0] ^= 0xff;
        }
        let header = format!(
            "HTTP/1.1 206 Partial Content\r\nContent-Range: bytes {start}-{end}/{}\r\nContent-Length: {}\r\nConnection: keep-alive\r\n\r\n",
            bytes.len(),
            slice.len()
        );
        if stream.write_all(header.as_bytes()).is_err()
            || stream.write_all(&slice).is_err()
            || stream.flush().is_err()
        {
            return;
        }
    }
}

#[test]
fn webseed_only_single_file_downloads_without_peers() {
    let payload = payload();
    let seed = HttpSeed::start(vec![("/payload.bin".into(), payload.clone())]);
    let base = format!("{}/", seed.base);
    let (torrent_bytes, _hash, _info) = torrent_with_url_list(&payload, "payload.bin", &base);
    let meta = parse_torrent(&torrent_bytes).unwrap();
    assert_eq!(meta.webseeds, vec![base.clone()]);
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/payload.bin"),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(status.content_id, Some(ContentId::from_bytes(&payload)));
    assert_eq!(status.provenance.webseeds, vec![base]);
    assert_eq!(registrar.records.lock().unwrap().len(), 1);
    // One piece-aligned range request per piece, nothing else.
    assert_eq!(seed.request_count(), status.piece_count);
    for request in seed.requests.lock().unwrap().iter() {
        assert!(
            request.starts_with("/payload.bin range=Some(\"bytes="),
            "{request}"
        );
    }
}

#[test]
fn webseed_multi_file_piece_spanning_files() {
    let first = payload_of(40_000);
    let second: Vec<u8> = payload_of(40_000).into_iter().rev().collect();
    let seed = HttpSeed::start(vec![
        ("/mirror/bundle/a.bin".into(), first.clone()),
        ("/mirror/bundle/dir/b.bin".into(), second.clone()),
    ]);
    let base = format!("{}/mirror/", seed.base);
    let (torrent_bytes, _hash, _info) = multi_torrent_with_url_list(
        &[("a.bin", first.clone()), ("dir/b.bin", second.clone())],
        &[&base],
    );
    let meta = parse_torrent(&torrent_bytes).unwrap();
    assert_eq!(meta.webseeds, vec![base]);
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_torrent(&torrent_bytes, AcquisitionOptions::new("/library/bundle"))
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(status.verified_pieces, status.piece_count);
    let records = registrar.records.lock().unwrap();
    assert_eq!(records.len(), 2);
    assert!(records.iter().any(|record| record.1 == first));
    assert!(records.iter().any(|record| record.1 == second));
    let requests = seed.requests.lock().unwrap();
    assert!(
        requests
            .iter()
            .any(|r| r.starts_with("/mirror/bundle/a.bin "))
    );
    assert!(
        requests
            .iter()
            .any(|r| r.starts_with("/mirror/bundle/dir/b.bin "))
    );
}

#[test]
fn webseed_redirect_is_followed() {
    let payload = payload();
    let seed = HttpSeed::start_mode(
        vec![("/files/payload.bin".into(), payload.clone())],
        false,
        Some(("/redir/".into(), "/files/".into())),
    );
    let base = format!("{}/redir/", seed.base);
    let (torrent_bytes, _hash, _info) = torrent_with_url_list(&payload, "payload.bin", &base);
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/payload.bin"),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(status.content_id, Some(ContentId::from_bytes(&payload)));
}

#[test]
fn corrupt_webseed_is_dropped_and_peer_completes() {
    let payload = payload();
    let http = HttpSeed::start_mode(vec![("/payload.bin".into(), payload.clone())], true, None);
    let base = format!("{}/", http.base);
    let (torrent_bytes, _hash, info_bytes) = torrent_with_url_list(&payload, "payload.bin", &base);
    // Slow peer so the webseed worker certainly claims (and poisons) a
    // piece before the peer can finish the whole torrent alone.
    let seed = Seed::start(payload.clone(), info_bytes, Duration::from_millis(20));
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/payload.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(status.content_id, Some(ContentId::from_bytes(&payload)));
    assert!(http.request_count() >= 1, "webseed was never tried");
}

#[test]
fn magnet_ws_is_carried_and_used_after_metadata() {
    let payload = payload();
    let http = HttpSeed::start(vec![("/magnet.bin".into(), payload.clone())]);
    let (torrent_bytes, info_hash, info_bytes) = torrent(&payload, "magnet.bin");
    let _ = torrent_bytes;
    let seed = Seed::start(payload.clone(), info_bytes, Duration::from_millis(20));
    let ws = format!("{}/", http.base);
    let ws_encoded = ws.replace(':', "%3A").replace('/', "%2F");
    let uri = format!(
        "magnet:?xt=urn:btih:{}&dn=magnet.bin&x.pe={}&ws={ws_encoded}",
        hex::encode(&info_hash),
        seed.addr
    );
    let parsed = parse_magnet(&uri).unwrap();
    assert_eq!(parsed.webseeds, vec![ws.clone()]);
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let id = manager
        .add_magnet(&uri, AcquisitionOptions::new("/library/magnet.bin"))
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(status.provenance.webseeds, vec![ws]);
    assert!(http.request_count() >= 1, "magnet ws= was never fetched");
}

#[test]
fn protected_hostname_webseed_is_refused_without_connecting() {
    let payload = payload();
    let http = HttpSeed::start(vec![("/payload.bin".into(), payload.clone())]);
    // Same server, hostname form: under a protected profile this must be
    // refused before any DNS lookup or socket, never resolved direct.
    let hostname_base = format!("{}/", http.base.replace("127.0.0.1", "localhost"));
    let (torrent_bytes, _hash, _info) =
        torrent_with_url_list(&payload, "payload.bin", &hostname_base);
    let protected = ProtectedTransport {
        interface: "fixturewg0".into(),
        bind_address: Ipv4Addr::LOCALHOST.into(),
        label: "fixture-vpn".into(),
    };
    let fixture = FixtureTunnel::new(protected.clone());
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.transport = TransportProfile::Protected(protected);
    config.tunnel_probe = Arc::new(fixture);
    config.registrar = Arc::new(registrar.clone());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/payload.bin"),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Failed, "{status:?}");
    assert!(
        status.detail.unwrap().contains("literal webseed IP"),
        "hostname webseed refusal must be the typed reason"
    );
    assert_eq!(http.request_count(), 0, "refused webseed still connected");
    assert!(registrar.records.lock().unwrap().is_empty());
}

#[test]
fn protected_literal_ip_webseed_downloads_bound_to_tunnel() {
    let payload = payload();
    let http = HttpSeed::start(vec![("/payload.bin".into(), payload.clone())]);
    let base = format!("{}/", http.base);
    let (torrent_bytes, _hash, _info) = torrent_with_url_list(&payload, "payload.bin", &base);
    let protected = ProtectedTransport {
        interface: "fixturewg0".into(),
        bind_address: Ipv4Addr::LOCALHOST.into(),
        label: "fixture-vpn".into(),
    };
    let fixture = FixtureTunnel::new(protected.clone());
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let mut config = ManagerConfig::new(&root);
    config.max_active = 1;
    config.transport = TransportProfile::Protected(protected);
    config.tunnel_probe = Arc::new(fixture);
    config.registrar = Arc::new(registrar.clone());
    let manager = AcquisitionManager::new(config);
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/payload.bin"),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let status = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(status.content_id, Some(ContentId::from_bytes(&payload)));
}

#[derive(Clone, Default)]
struct FlakyRegistrar {
    inner: RecordingRegistrar,
    fail_next: Arc<AtomicBool>,
}

impl ContentRegistrar for FlakyRegistrar {
    fn register(
        &self,
        path: &str,
        staged_file: &std::path::Path,
        content_id: &ContentId,
        media_type: &str,
        provenance: &SourceProvenance,
    ) -> Result<RegisterOutcome, Error> {
        if self.fail_next.swap(false, Ordering::SeqCst) {
            return Err(Error::Registration("fixture registrar outage".into()));
        }
        self.inner
            .register(path, staged_file, content_id, media_type, provenance)
    }
}

fn manager_with_registrar(
    staging: &std::path::Path,
    registrar: FlakyRegistrar,
) -> AcquisitionManager {
    let mut config = ManagerConfig::new(staging);
    config.max_active = 1;
    config.registrar = Arc::new(registrar);
    AcquisitionManager::new(config)
}

#[test]
fn failed_job_requeues_on_readd_merging_sources_and_retains_verified() {
    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "requeue.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    let root = tempdir();
    let registrar = FlakyRegistrar::default();
    registrar.fail_next.store(true, Ordering::SeqCst);
    let manager = manager_with_registrar(&root, registrar.clone());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/requeue.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let failed = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(failed.phase, AcquisitionPhase::Failed, "{failed:?}");
    assert_eq!(failed.verified_pieces, failed.piece_count);
    let accepts_before = seed.accepts.load(Ordering::SeqCst);

    // Re-add with new tracker/webseed and no peer: merged + requeued,
    // retained verified pieces complete without contacting the seed.
    let mut options = AcquisitionOptions::new("/library/requeue.bin");
    options.trackers = vec!["https://127.0.0.1:1/announce".into()];
    options.webseeds = vec!["http://127.0.0.1:1/".into()];
    let outcome = manager
        .add_torrent_with_outcome(&torrent_bytes, options)
        .unwrap();
    assert_eq!(outcome.id, id);
    assert!(outcome.requeued, "{outcome:?}");
    assert!(!outcome.deduped);
    let queued = manager.status(&id).unwrap();
    assert_eq!(queued.phase, AcquisitionPhase::Queued);
    assert_eq!(queued.verified_pieces, queued.piece_count);
    assert!(
        queued
            .provenance
            .trackers
            .contains(&"https://127.0.0.1:1/announce".to_owned()),
        "{queued:?}"
    );
    assert!(
        queued
            .provenance
            .webseeds
            .contains(&"http://127.0.0.1:1/".to_owned()),
        "{queued:?}"
    );
    manager.start_pending().unwrap();
    let complete = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(complete.phase, AcquisitionPhase::Complete, "{complete:?}");
    assert_eq!(complete.content_id, Some(ContentId::from_bytes(&payload)));
    assert_eq!(
        seed.accepts.load(Ordering::SeqCst),
        accepts_before,
        "retained verified pieces must not be re-fetched"
    );
    // A Complete job dedupes unchanged on re-add.
    let again = manager
        .add_torrent_with_outcome(
            &torrent_bytes,
            AcquisitionOptions::new("/library/requeue.bin"),
        )
        .unwrap();
    assert!(again.deduped && !again.requeued, "{again:?}");
}

#[test]
fn resume_requeues_failed_job() {
    let payload = payload();
    let (torrent_bytes, _hash, info_bytes) = torrent(&payload, "resume-failed.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    let root = tempdir();
    let registrar = FlakyRegistrar::default();
    registrar.fail_next.store(true, Ordering::SeqCst);
    let manager = manager_with_registrar(&root, registrar.clone());
    let id = manager
        .add_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("/library/resume-failed.bin").with_peer(seed.addr),
        )
        .unwrap();
    manager.start_pending().unwrap();
    let failed = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(failed.phase, AcquisitionPhase::Failed, "{failed:?}");
    manager.resume(&id).unwrap();
    let complete = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(complete.phase, AcquisitionPhase::Complete, "{complete:?}");
    assert_eq!(complete.content_id, Some(ContentId::from_bytes(&payload)));
}

#[test]
fn failed_magnet_requeues_on_readd_with_new_peer_tracker_webseed() {
    let payload = payload();
    let (_torrent_bytes, info_hash, info_bytes) = torrent(&payload, "magnet-requeue.bin");
    let seed = Seed::start(payload.clone(), info_bytes, Duration::ZERO);
    // A refused loopback port: metadata peer unreachable, job fails.
    let dead = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let dead_addr = dead.local_addr().unwrap();
    drop(dead);
    let root = tempdir();
    let registrar = RecordingRegistrar::default();
    let manager = manager(&root, registrar.clone());
    let uri = format!(
        "magnet:?xt=urn:btih:{}&dn=magnet-requeue.bin&x.pe={dead_addr}",
        hex::encode(&info_hash)
    );
    let id = manager
        .add_magnet(&uri, AcquisitionOptions::new("/library/magnet-requeue.bin"))
        .unwrap();
    manager.start_pending().unwrap();
    let failed = manager.wait(&id, Duration::from_secs(10)).unwrap();
    assert_eq!(failed.phase, AcquisitionPhase::Failed, "{failed:?}");

    let ws = "http://127.0.0.1:1/";
    let ws_encoded = ws.replace(':', "%3A").replace('/', "%2F");
    let tr_encoded = "https%3A%2F%2F127.0.0.1%3A1%2Fannounce";
    let uri2 = format!(
        "magnet:?xt=urn:btih:{}&dn=magnet-requeue.bin&x.pe={}&tr={tr_encoded}&ws={ws_encoded}",
        hex::encode(&info_hash),
        seed.addr
    );
    let outcome = manager
        .add_magnet_with_outcome(
            &uri2,
            AcquisitionOptions::new("/library/magnet-requeue.bin"),
        )
        .unwrap();
    assert!(outcome.requeued, "{outcome:?}");
    let queued = manager.status(&id).unwrap();
    assert!(
        queued
            .provenance
            .trackers
            .contains(&"https://127.0.0.1:1/announce".to_owned()),
        "{queued:?}"
    );
    assert!(
        queued.provenance.webseeds.contains(&ws.to_owned()),
        "{queued:?}"
    );
    manager.start_pending().unwrap();
    let complete = manager.wait(&id, Duration::from_secs(15)).unwrap();
    assert_eq!(complete.phase, AcquisitionPhase::Complete, "{complete:?}");
    assert_eq!(complete.content_id, Some(ContentId::from_bytes(&payload)));
}

// ---- Seeding + metrics loopback proofs -------------------------------------
// Our seeder serves our leecher over loopback only: no tracker, no DHT, no
// clearnet. Caps, pause/resume/stop, ut_metadata serve, link-farm extents
// (including synthesized .pad zeros), policy refusal, inference auto-pause,
// and the /metrics series moving are all proven here.

fn seed_config() -> SeedConfig {
    SeedConfig {
        listen_addr: "127.0.0.1:0".parse().unwrap(),
        disk_limit_percent: 100,
        choke_interval_ms: 200,
        announce_interval_secs: 3600,
        ..SeedConfig::default()
    }
}

fn seed_request(source_root: &std::path::Path) -> SeedRequest {
    SeedRequest {
        source_root: source_root.to_path_buf(),
        license: "MIT".into(),
        egress: "clearnet-explicit".into(),
        terms_gated: false,
        trackers: Vec::new(),
        config: seed_config(),
    }
}

fn wait_seed_running(manager: &AcquisitionManager, id: &str) -> crate::SeedReceipt {
    let deadline = Instant::now() + Duration::from_secs(30);
    while Instant::now() < deadline {
        if let Some(receipt) = manager.seed_receipt(id)
            && receipt.state == "running"
        {
            return receipt;
        }
        thread::sleep(Duration::from_millis(10));
    }
    panic!(
        "seeder {id} never reached running: {:?}",
        manager.seed_receipt(id)
    );
}

fn staging_view(root: &std::path::Path, files: &[(&str, &[u8])]) -> std::path::PathBuf {
    let view = root.join("link-farm");
    for (path, bytes) in files {
        let target = view.join(path);
        std::fs::create_dir_all(target.parent().unwrap()).unwrap();
        std::fs::write(&target, bytes).unwrap();
    }
    view
}

#[test]
fn seed_serves_leecher_loopback_pause_resume_stop_and_metrics_move() {
    let payload = payload_of(1024 * 1024);
    let (torrent_bytes, info_hash, _info) = torrent(&payload, "seed.bin");
    let id = hex::encode(&info_hash);
    let root = tempdir();
    let view = staging_view(&root, &[("seed.bin", &payload)]);

    let seeder = manager(&root.join("seeder"), RecordingRegistrar::default());
    let before = seeder.metrics_text();
    assert!(
        before.contains("fungos_torrent_upload_bytes_total 0"),
        "{before}"
    );
    assert!(before.contains("acquisition_seeding 0"), "{before}");
    let receipt = seeder
        .seed_start_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("library/seed"),
            seed_request(&view),
        )
        .unwrap();
    assert_eq!(receipt.egress, "clearnet-explicit");
    assert_eq!(receipt.license, "MIT");
    let receipt = wait_seed_running(&seeder, &id);
    let listen: SocketAddr = receipt.listen_addr.parse().unwrap();
    assert_eq!(seeder.status(&id).unwrap().phase, AcquisitionPhase::Seeding);
    assert!(seeder.metrics_text().contains("acquisition_seeding 1"));

    let registrar = RecordingRegistrar::default();
    let leecher = manager(&root.join("leecher"), registrar.clone());
    let options = AcquisitionOptions::new("library/seed-copy").with_peer(listen);
    let leecher_id = leecher.add_torrent(&torrent_bytes, options).unwrap();
    leecher.start(&leecher_id).unwrap();
    let status = leecher.wait(&leecher_id, Duration::from_secs(60)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(status.downloaded_bytes, payload.len() as u64);
    assert_eq!(registrar.records.lock().unwrap()[0].1, payload);

    let receipt = seeder.seed_receipt(&id).unwrap();
    assert!(
        receipt.uploaded_bytes >= payload.len() as u64,
        "{receipt:?}"
    );
    assert!(receipt.peers_peak >= 1, "{receipt:?}");
    let during = seeder.metrics_text();
    assert!(
        !during.contains("fungos_torrent_upload_bytes_total 0"),
        "upload counter must move: {during}"
    );
    assert!(
        during.contains("acquisition_jobs{state=\"seeding\"} 1"),
        "{during}"
    );
    assert!(
        during.contains("acquisition_egress_bytes_total{profile=\"clearnet-explicit\"}"),
        "{during}"
    );
    let leecher_metrics = leecher.metrics_text();
    assert!(
        !leecher_metrics.contains("fungos_torrent_download_bytes_total 0"),
        "download counter must move: {leecher_metrics}"
    );

    // Pause: peers drop to 0 and the listener closes.
    let receipt = seeder.seed_pause(&id).unwrap();
    assert_eq!(receipt.state, "paused");
    assert_eq!(receipt.peers_connected, 0);
    let status = seeder.status(&id).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::SeedPaused);
    assert_eq!(status.peers_connected, 0);
    let deadline = Instant::now() + Duration::from_secs(5);
    while TcpStream::connect_timeout(&listen, Duration::from_millis(200)).is_ok() {
        assert!(
            Instant::now() < deadline,
            "listener still accepting after pause"
        );
        thread::sleep(Duration::from_millis(50));
    }

    // Resume via the generic verb, then stop for good.
    seeder.resume(&id).unwrap();
    let receipt = wait_seed_running(&seeder, &id);
    assert!(receipt.uploaded_bytes >= payload.len() as u64);
    let receipt = seeder.seed_stop(&id).unwrap();
    assert_eq!(receipt.state, "stopped");
    assert_eq!(receipt.peers_connected, 0);
    assert_eq!(
        seeder.status(&id).unwrap().phase,
        AcquisitionPhase::Complete
    );
    assert!(seeder.metrics_text().contains("acquisition_seeding 0"));
}

#[test]
fn seed_rate_cap_is_measured_on_loopback() {
    let payload = payload_of(512 * 1024);
    let (torrent_bytes, info_hash, _info) = torrent(&payload, "capped.bin");
    let id = hex::encode(&info_hash);
    let root = tempdir();
    let view = staging_view(&root, &[("capped.bin", &payload)]);
    let seeder = manager(&root.join("seeder"), RecordingRegistrar::default());
    let mut request = seed_request(&view);
    request.config.aggregate_upload_bps = 200_000;
    request.config.per_torrent_upload_bps = 200_000;
    request.config.per_peer_upload_bps = 200_000;
    seeder
        .seed_start_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("library/capped"),
            request,
        )
        .unwrap();
    let receipt = wait_seed_running(&seeder, &id);
    let listen: SocketAddr = receipt.listen_addr.parse().unwrap();

    let leecher = manager(&root.join("leecher"), RecordingRegistrar::default());
    let options = AcquisitionOptions::new("library/capped-copy").with_peer(listen);
    let leecher_id = leecher.add_torrent(&torrent_bytes, options).unwrap();
    let started = Instant::now();
    leecher.start(&leecher_id).unwrap();
    // Peers gauge must be live while the capped transfer runs.
    let mut saw_peer = false;
    while started.elapsed() < Duration::from_secs(30) {
        if seeder
            .metrics_text()
            .contains("fungos_torrent_peers_connected 1")
        {
            saw_peer = true;
            break;
        }
        if leecher.status(&leecher_id).unwrap().phase == AcquisitionPhase::Complete {
            break;
        }
        thread::sleep(Duration::from_millis(20));
    }
    let status = leecher.wait(&leecher_id, Duration::from_secs(60)).unwrap();
    let elapsed = started.elapsed();
    assert_eq!(status.phase, AcquisitionPhase::Complete);
    assert!(saw_peer, "peers_connected never showed the leecher");
    // 512 KiB at 200_000 B/s with a 50_000 burst cannot finish under ~2.3s.
    assert!(
        elapsed >= Duration::from_millis(1800),
        "cap not enforced: {elapsed:?} for {} bytes",
        payload.len()
    );
    seeder.seed_stop(&id).unwrap();
}

#[test]
fn seed_serves_ut_metadata_to_magnet_leecher() {
    let payload = payload_of(200_000);
    let (torrent_bytes, info_hash, _info) = torrent(&payload, "magnet-seed.bin");
    let id = hex::encode(&info_hash);
    let root = tempdir();
    let view = staging_view(&root, &[("magnet-seed.bin", &payload)]);
    let seeder = manager(&root.join("seeder"), RecordingRegistrar::default());
    seeder
        .seed_start_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("library/magnet-seed"),
            seed_request(&view),
        )
        .unwrap();
    let receipt = wait_seed_running(&seeder, &id);
    let listen: SocketAddr = receipt.listen_addr.parse().unwrap();

    let registrar = RecordingRegistrar::default();
    let leecher = manager(&root.join("leecher"), registrar.clone());
    let magnet = format!("magnet:?xt=urn:btih:{id}&dn=magnet-seed.bin");
    let options = AcquisitionOptions::new("library/magnet-copy").with_peer(listen);
    let leecher_id = leecher.add_magnet(&magnet, options).unwrap();
    leecher.start(&leecher_id).unwrap();
    let status = leecher.wait(&leecher_id, Duration::from_secs(60)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    assert_eq!(registrar.records.lock().unwrap()[0].1, payload);
    seeder.seed_stop(&id).unwrap();
}

#[test]
fn seed_multi_file_link_farm_synthesizes_pad_extents() {
    let a = payload_of(70_000);
    let b = payload_of(90_000);
    let pad = vec![0u8; 100];
    let (torrent_bytes, info_hash, _info, _concat) = multi_torrent(
        &[
            ("a.bin", a.clone()),
            (".pad/1-100", pad),
            ("dir/b.bin", b.clone()),
        ],
        None,
    );
    let id = hex::encode(&info_hash);
    let root = tempdir();
    // Link-farm view excludes .pad (synthesized) and any dotfiles.
    let view = staging_view(&root, &[("a.bin", &a), ("dir/b.bin", &b)]);
    let seeder = manager(&root.join("seeder"), RecordingRegistrar::default());
    seeder
        .seed_start_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("library/multi"),
            seed_request(&view),
        )
        .unwrap();
    let receipt = wait_seed_running(&seeder, &id);
    let listen: SocketAddr = receipt.listen_addr.parse().unwrap();

    let registrar = RecordingRegistrar::default();
    let leecher = manager(&root.join("leecher"), registrar.clone());
    let options = AcquisitionOptions::new("library/multi-copy").with_peer(listen);
    let leecher_id = leecher.add_torrent(&torrent_bytes, options).unwrap();
    leecher.start(&leecher_id).unwrap();
    let status = leecher.wait(&leecher_id, Duration::from_secs(60)).unwrap();
    assert_eq!(status.phase, AcquisitionPhase::Complete, "{status:?}");
    let records = registrar.records.lock().unwrap();
    assert!(records.iter().any(|record| record.1 == a));
    assert!(records.iter().any(|record| record.1 == b));
    seeder.seed_stop(&id).unwrap();
}

#[test]
fn seed_policy_refuses_unlisted_license_terms_and_unlabelled_egress() {
    let payload = payload_of(50_000);
    let (torrent_bytes, _hash, _info) = torrent(&payload, "policy.bin");
    let root = tempdir();
    let view = staging_view(&root, &[("policy.bin", &payload)]);
    let seeder = manager(&root.join("seeder"), RecordingRegistrar::default());

    let mut request = seed_request(&view);
    request.license = "GPL-3.0".into();
    assert!(
        seeder
            .seed_start_torrent(
                &torrent_bytes,
                AcquisitionOptions::new("library/p"),
                request
            )
            .is_err()
    );
    let mut request = seed_request(&view);
    request.terms_gated = true;
    assert!(
        seeder
            .seed_start_torrent(
                &torrent_bytes,
                AcquisitionOptions::new("library/p"),
                request
            )
            .is_err()
    );
    let mut request = seed_request(&view);
    request.egress = "direct".into();
    assert!(
        seeder
            .seed_start_torrent(
                &torrent_bytes,
                AcquisitionOptions::new("library/p"),
                request
            )
            .is_err()
    );
    let mut request = seed_request(&view);
    request.config.aggregate_upload_bps = crate::AGGREGATE_UPLOAD_BPS + 1;
    assert!(
        seeder
            .seed_start_torrent(
                &torrent_bytes,
                AcquisitionOptions::new("library/p"),
                request
            )
            .is_err()
    );
    assert!(!seeder.any_seeding());
}

#[test]
fn seed_inference_hook_auto_pauses_to_zero_peers() {
    let payload = payload_of(100_000);
    let (torrent_bytes, info_hash, _info) = torrent(&payload, "infer.bin");
    let id = hex::encode(&info_hash);
    let root = tempdir();
    let view = staging_view(&root, &[("infer.bin", &payload)]);
    let busy = Arc::new(AtomicBool::new(false));
    let hook = Arc::clone(&busy);
    let mut config = ManagerConfig::new(root.join("seeder"));
    config.registrar = Arc::new(RecordingRegistrar::default());
    config.seed_inference_busy = Arc::new(move || hook.load(Ordering::SeqCst));
    let seeder = AcquisitionManager::new(config);
    seeder
        .seed_start_torrent(
            &torrent_bytes,
            AcquisitionOptions::new("library/infer"),
            seed_request(&view),
        )
        .unwrap();
    wait_seed_running(&seeder, &id);
    busy.store(true, Ordering::SeqCst);
    wait_for(
        &seeder,
        &id,
        |phase| phase == AcquisitionPhase::SeedPaused,
        Duration::from_secs(10),
    );
    let receipt = seeder.seed_receipt(&id).unwrap();
    assert_eq!(receipt.peers_connected, 0);
    assert_eq!(receipt.reason.as_deref(), Some("inference_active"));
    busy.store(false, Ordering::SeqCst);
    seeder.resume(&id).unwrap();
    wait_seed_running(&seeder, &id);
    seeder.seed_stop(&id).unwrap();
}
