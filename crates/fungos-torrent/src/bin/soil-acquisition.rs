//! Acquisition Spore sidecar and durable queue daemon.
//!
//! Provider mode reads one newline-delimited JSON request from stdin and writes
//! one response to stdout, matching the Mycelium MCP provider contract. Mutating
//! actions are sent to a single state-root daemon over a Unix socket so the
//! durable queue, bounded worker pool, and pause/resume/cancel controls survive
//! short-lived MCP invocations. The daemon is an explicit operator action: a
//! magnet URI is never fetched merely because it appeared in text; it is queued
//! only by an explicit `add` call with an explicit profile and durability.

use std::{
    fs::{self, OpenOptions},
    io::{BufRead, BufReader, Read, Write},
    net::{SocketAddr, TcpStream},
    os::unix::net::{UnixListener, UnixStream},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::Arc,
    thread,
    time::{Duration, Instant},
};

use fungos_content::ContentId;
use fungos_torrent::{
    AcquisitionManager, AcquisitionOptions, AcquisitionStatus, DurabilityClass, Error,
    ManagerConfig, MetricsExporter, ProtectedTransport, SeedConfig, SeedRequest, TransportProfile,
    VfsRegistrar,
};
use serde_json::{Value, json};

const VERSION: &str = env!("CARGO_PKG_VERSION");
const DEFAULT_IDLE_SECS: u64 = 120;

struct RuntimePaths {
    state_root: PathBuf,
    staging_root: PathBuf,
    queue_root: PathBuf,
    vfs_root: PathBuf,
    socket_path: PathBuf,
    max_active: usize,
    idle_timeout: Duration,
    connect_timeout: Duration,
    io_timeout: Duration,
    /// `/metrics` scrape endpoint; `None` when ACQUISITION_METRICS_ADDR=off.
    metrics_addr: Option<SocketAddr>,
    seed_listen_addr: SocketAddr,
    inference_probe_url: Option<String>,
    seed_autopause_file: Option<PathBuf>,
}

impl RuntimePaths {
    fn from_env() -> Result<Self, String> {
        let home = std::env::var_os("HOME")
            .map(PathBuf::from)
            .ok_or_else(|| "HOME is not set".to_owned())?;
        let state_root = std::env::var_os("ACQUISITION_STATE_ROOT")
            .map(PathBuf::from)
            .unwrap_or_else(|| home.join(".local/share/fungos/acquisition"));
        let staging_root = state_root.join("staging");
        let queue_root = state_root.join("queue");
        let vfs_root = std::env::var_os("ACQUISITION_VFS_ROOT")
            .map(PathBuf::from)
            .unwrap_or_else(|| state_root.join("vfs"));
        let max_active = env_parse("ACQUISITION_MAX_ACTIVE", 2usize)?.clamp(1, 16);
        let idle_timeout = Duration::from_secs(env_parse(
            "ACQUISITION_DAEMON_IDLE_SECS",
            DEFAULT_IDLE_SECS,
        )?);
        let connect_timeout =
            Duration::from_millis(env_parse("ACQUISITION_CONNECT_TIMEOUT_MS", 5000u64)?);
        let io_timeout = Duration::from_millis(env_parse("ACQUISITION_IO_TIMEOUT_MS", 10000u64)?);
        let metrics_addr = match std::env::var("ACQUISITION_METRICS_ADDR") {
            Ok(value) if value.trim() == "off" => None,
            Ok(value) if !value.trim().is_empty() => Some(
                value
                    .trim()
                    .parse()
                    .map_err(|_| format!("ACQUISITION_METRICS_ADDR invalid: {value:?}"))?,
            ),
            _ => Some("127.0.0.1:39094".parse().expect("static addr")),
        };
        let seed_listen_addr = match std::env::var("ACQUISITION_SEED_LISTEN_ADDR") {
            Ok(value) if !value.trim().is_empty() => value
                .trim()
                .parse()
                .map_err(|_| format!("ACQUISITION_SEED_LISTEN_ADDR invalid: {value:?}"))?,
            _ => "0.0.0.0:6881".parse().expect("static addr"),
        };
        let inference_probe_url = std::env::var("ACQUISITION_INFERENCE_PROBE_URL")
            .ok()
            .filter(|value| !value.trim().is_empty());
        let seed_autopause_file =
            std::env::var_os("ACQUISITION_SEED_AUTOPAUSE_FILE").map(PathBuf::from);
        Ok(Self {
            socket_path: state_root.join("daemon.sock"),
            state_root,
            staging_root,
            queue_root,
            vfs_root,
            max_active,
            idle_timeout,
            connect_timeout,
            io_timeout,
            metrics_addr,
            seed_listen_addr,
            inference_probe_url,
            seed_autopause_file,
        })
    }

    fn manager(&self) -> Result<AcquisitionManager, String> {
        fs::create_dir_all(&self.staging_root).map_err(|error| error.to_string())?;
        fs::create_dir_all(&self.queue_root).map_err(|error| error.to_string())?;
        fs::create_dir_all(&self.vfs_root).map_err(|error| error.to_string())?;
        let registrar = VfsRegistrar::open(&self.vfs_root)
            .map_err(|error| format!("open acquisition VFS: {error}"))?;
        let mut config = ManagerConfig::new(&self.staging_root).with_queue_root(&self.queue_root);
        config.max_active = self.max_active;
        config.registrar = Arc::new(registrar);
        config.connect_timeout = self.connect_timeout;
        config.io_timeout = self.io_timeout;
        let probe_url = self.inference_probe_url.clone();
        let autopause_file = self.seed_autopause_file.clone();
        config.seed_inference_busy = Arc::new(move || {
            if let Some(path) = &autopause_file
                && path.exists()
            {
                return true;
            }
            match &probe_url {
                Some(url) => inference_busy(url),
                None => false,
            }
        });
        Ok(AcquisitionManager::new(config))
    }
}

fn env_parse<T>(name: &str, default: T) -> Result<T, String>
where
    T: std::str::FromStr,
    T::Err: std::fmt::Display,
{
    match std::env::var(name) {
        Ok(value) if !value.trim().is_empty() => value
            .parse::<T>()
            .map_err(|error| format!("{name}: {error}")),
        _ => Ok(default),
    }
}

/// Inference auto-pause probe: true while the inference server reports
/// running requests (vLLM `num_requests_running` in /metrics text, or a
/// JSON `num_requests_running` field). Fail-closed: a configured probe
/// that cannot be read pauses seeding rather than competing blind.
fn inference_busy(url: &str) -> bool {
    let Some(rest) = url.strip_prefix("http://") else {
        return true;
    };
    let (host_port, path) = match rest.split_once('/') {
        Some((host_port, path)) => (host_port, format!("/{path}")),
        None => (rest, "/".to_owned()),
    };
    let Ok(addr) = host_port.parse::<SocketAddr>() else {
        return true;
    };
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(500)) else {
        return true;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
    let request = format!("GET {path} HTTP/1.1\r\nHost: {host_port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() {
        return true;
    }
    let mut body = String::new();
    if stream.read_to_string(&mut body).is_err() {
        return true;
    }
    for line in body.lines() {
        if let Some(value) = line
            .split("num_requests_running")
            .nth(1)
            .map(|rest| rest.rsplit('}').next().unwrap_or(rest))
            .and_then(|rest| {
                rest.split(|c: char| !(c.is_ascii_digit() || c == '.'))
                    .find(|part| !part.is_empty())
            })
            && let Ok(running) = value.parse::<f64>()
        {
            return running > 0.0;
        }
    }
    // Probe answered but carries no running-request gauge: treat a 200 as
    // idle only when the body says so, otherwise fail closed.
    !body.contains("200") || body.contains("\"busy\":true") || body.contains("\"busy\": true")
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args
        .first()
        .is_some_and(|arg| arg == "--version" || arg == "-V")
    {
        println!("soil-acquisition {VERSION}");
        return;
    }
    if args.first().is_some_and(|arg| arg == "--daemon") {
        if let Err(error) = run_daemon() {
            eprintln!("soil-acquisition daemon: {error}");
            std::process::exit(1);
        }
        return;
    }
    if let Err(error) = run_provider() {
        let response = json!({"ok": false, "error": "io", "message": error});
        println!("{response}");
        std::process::exit(1);
    }
}

fn run_provider() -> Result<(), String> {
    let mut raw = String::new();
    std::io::stdin()
        .read_to_string(&mut raw)
        .map_err(|error| format!("read request: {error}"))?;
    let request_line = raw
        .lines()
        .find(|line| !line.trim().is_empty())
        .ok_or_else(|| "empty provider request".to_owned())?;
    let request: Value = serde_json::from_str(request_line)
        .map_err(|error| format!("invalid request JSON: {error}"))?;
    let method = request
        .get("method")
        .and_then(Value::as_str)
        .ok_or_else(|| "request is missing method".to_owned())?;
    let payload = request
        .get("payload")
        .or_else(|| request.get("params"))
        .cloned()
        .unwrap_or_else(|| json!({}));
    let paths = RuntimePaths::from_env()?;
    let response = match dispatch(&paths, method, payload) {
        Ok(payload) => json!({"ok": true, "payload": payload}),
        Err(error) => json!({"ok": false, "error": "denied", "message": error}),
    };
    println!("{response}");
    Ok(())
}

fn dispatch(paths: &RuntimePaths, method: &str, payload: Value) -> Result<Value, String> {
    match method {
        "identity" => Ok(json!({
            "provider": "acquisition",
            "version": VERSION,
            "spore": "dev.fungos.acquisition",
            "state_root": paths.state_root,
            "vfs_root": paths.vfs_root,
            "max_active": paths.max_active,
            "explicit_action_required": true,
            "automatic_text_recognition": false,
            "add_torrent": true,
            "requeue_on_readd": true,
            "https_trackers": true,
            "seeding": true,
            "seed_max_seeders": fungos_torrent::MAX_SEEDERS,
            "seed_aggregate_upload_bps": fungos_torrent::AGGREGATE_UPLOAD_BPS,
            "seed_per_torrent_upload_bps": fungos_torrent::PER_TORRENT_UPLOAD_BPS,
            "seed_license_allowlist": fungos_torrent::LICENSE_ALLOWLIST,
            "metrics_addr": paths.metrics_addr.map(|addr| addr.to_string()),
            "seed_listen_addr": paths.seed_listen_addr.to_string(),
        })),
        "capabilities" => Ok(operations_catalog()),
        "status" => {
            let request = json!({"method": "status", "payload": payload});
            if let Some(response) = try_send(&paths.socket_path, &request)? {
                return Ok(response);
            }
            let id = required_str(&payload, "id")?;
            let manager = paths.manager()?;
            to_value(manager.status(id).map_err(display_error)?)
        }
        "list" => {
            let request = json!({"method": "list", "payload": payload});
            if let Some(response) = try_send(&paths.socket_path, &request)? {
                return Ok(response);
            }
            let manager = paths.manager()?;
            let mut jobs = manager.list().map_err(display_error)?;
            jobs.sort_by(|a, b| b.updated_at_ms.cmp(&a.updated_at_ms).then(a.id.cmp(&b.id)));
            let limit = payload
                .get("limit")
                .and_then(Value::as_u64)
                .unwrap_or(50)
                .clamp(1, 200) as usize;
            let total = jobs.len();
            jobs.truncate(limit);
            Ok(json!({"jobs": jobs, "total": total, "limit": limit}))
        }
        "add" | "add_torrent" | "pause" | "resume" | "cancel" | "start_pending" | "seed_start"
        | "seed_pause" | "seed_stop" => request_daemon(paths, method, payload),
        "seed_status" => {
            let request = json!({"method": "seed_status", "payload": payload});
            if let Some(response) = try_send(&paths.socket_path, &request)? {
                return Ok(response);
            }
            let id = required_str(&payload, "id")?;
            let manager = paths.manager()?;
            Ok(json!({"job_id": id, "receipt": manager.seed_receipt(id)}))
        }
        other => Err(format!("unknown method: {other}")),
    }
}

fn operations_catalog() -> Value {
    json!({
        "provider": "acquisition",
        "protocol": "mycelium.mcp.provider.v1",
        "operations": [
            {"id": "identity", "effect": "read"},
            {"id": "capabilities", "effect": "read"},
            {"id": "add", "effect": "write", "requires": ["magnet_uri", "profile", "durability"]},
            {"id": "add_torrent", "effect": "write", "requires": ["torrent_base64", "profile", "durability"]},
            {"id": "status", "effect": "read"},
            {"id": "list", "effect": "read"},
            {"id": "pause", "effect": "write"},
            {"id": "resume", "effect": "write"},
            {"id": "cancel", "effect": "write"},
            {"id": "start_pending", "effect": "write"},
            {"id": "seed_start", "effect": "write", "requires": ["source_root", "license", "egress"]},
            {"id": "seed_pause", "effect": "write"},
            {"id": "seed_stop", "effect": "write"},
            {"id": "seed_status", "effect": "read"}
        ],
        "rules": [
            "explicit action only; text recognition never fetches",
            "profile and durability are required on add; profile=vpn requires explicit vpn_profile, configured host provider, and qualified isolated namespace",
            "dedupe by infohash across the persistent queue; re-adding a Failed job merges trackers/webseeds/peers and requeues it, resume also requeues Failed",
            "add_torrent accepts a base64 .torrent payload (url-list webseeds carried, no metadata peer needed); https trackers announce via rustls",
            "max_active is enforced by one state-root daemon",
            "verified VFS registration precedes Complete",
            "seeding is explicit seed_start only: license allowlist, terms-gated refused, egress=clearnet-explicit labelled, max 4 seeders, 20 Mbit/s aggregate / 10 Mbit/s per torrent, 32 peers, inference auto-pause, disk hard stop, 7d/500GB review budget; aggregate counters only, no peer retention",
            "metrics: GET /metrics on ACQUISITION_METRICS_ADDR (default 127.0.0.1:39094) exports fungos_torrent_download_bytes_total, fungos_torrent_upload_bytes_total, fungos_torrent_peers_connected, acquisition_jobs{state}, acquisition_seeding, acquisition_egress_bytes_total{profile}"
        ]
    })
}

fn to_value<T: serde::Serialize>(value: T) -> Result<Value, String> {
    serde_json::to_value(value).map_err(|error| error.to_string())
}

fn display_error(error: Error) -> String {
    error.to_string()
}

fn required_str<'a>(payload: &'a Value, key: &str) -> Result<&'a str, String> {
    payload
        .get(key)
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .ok_or_else(|| format!("{key} is required"))
}

fn parse_profile(payload: &Value) -> Result<TransportProfile, String> {
    let profile = payload
        .get("profile")
        .and_then(Value::as_str)
        .ok_or_else(|| "profile is required (direct, protected, or vpn)".to_owned())?;
    match profile {
        "direct" => Ok(TransportProfile::Direct),
        "vpn" => {
            let profile_id = payload
                .get("vpn_profile")
                .or_else(|| payload.get("vpnProfile"))
                .and_then(Value::as_str)
                .filter(|value| !value.trim().is_empty())
                .ok_or_else(|| "vpn_profile is required for profile=vpn".to_owned())?;
            let protected = fungos_torrent::vpn::resolve_runtime_profile(profile_id)
                .map_err(|error| format!("VPN profile refused: {error}"))?;
            Ok(TransportProfile::Protected(protected))
        }
        "protected" => {
            let raw = payload
                .get("protected_transport")
                .or_else(|| payload.get("protectedTransport"))
                .ok_or_else(|| {
                    "protected_transport is required for profile=protected".to_owned()
                })?;
            let interface = raw
                .get("interface")
                .or_else(|| raw.get("network_interface"))
                .or_else(|| raw.get("network-interface"))
                .and_then(Value::as_str)
                .filter(|value| !value.trim().is_empty())
                .ok_or_else(|| "protected_transport.interface is required".to_owned())?;
            let bind_address = raw
                .get("bind_address")
                .or_else(|| raw.get("bind-address"))
                .and_then(Value::as_str)
                .filter(|value| !value.trim().is_empty())
                .ok_or_else(|| "protected_transport.bind_address is required".to_owned())?;
            let bind_address = bind_address.parse().map_err(|_| {
                format!("protected_transport.bind_address is invalid: {bind_address}")
            })?;
            let label = raw
                .get("label")
                .and_then(Value::as_str)
                .filter(|value| !value.trim().is_empty())
                .unwrap_or("protected");
            Ok(TransportProfile::Protected(ProtectedTransport {
                interface: interface.to_owned(),
                bind_address,
                label: label.to_owned(),
            }))
        }
        other => Err(format!(
            "unknown profile {other:?}; expected direct, protected, or vpn"
        )),
    }
}

fn parse_durability(payload: &Value) -> Result<DurabilityClass, String> {
    let raw = payload
        .get("durability")
        .and_then(Value::as_str)
        .ok_or_else(|| "durability is required (d0, d1, d2, d3, or d4)".to_owned())?;
    match raw.to_ascii_lowercase().as_str() {
        "d0" => Ok(DurabilityClass::D0),
        "d1" => Ok(DurabilityClass::D1),
        "d2" => Ok(DurabilityClass::D2),
        "d3" => Ok(DurabilityClass::D3),
        "d4" => Ok(DurabilityClass::D4),
        other => Err(format!("unknown durability {other:?}; expected d0..d4")),
    }
}

fn default_output_path(magnet_uri: &str) -> String {
    let magnet = fungos_torrent::parse_magnet(magnet_uri).ok();
    let name = magnet
        .as_ref()
        .and_then(|magnet| magnet.display_name.clone())
        .filter(|name| !name.trim().is_empty());
    let id = magnet
        .map(|magnet| magnet.info_hash_hex())
        .unwrap_or_else(|| "magnet".to_owned());
    let cleaned: String = name
        .unwrap_or_else(|| id.clone())
        .chars()
        .map(|character| {
            if character.is_ascii_alphanumeric() || matches!(character, '.' | '-' | '_') {
                character
            } else {
                '_'
            }
        })
        .collect();
    let cleaned = cleaned.trim_matches('.').trim_matches('_');
    if cleaned.is_empty() {
        format!("library/{id}")
    } else {
        format!("library/{cleaned}")
    }
}

fn build_options(payload: &Value, default_output: String) -> Result<AcquisitionOptions, String> {
    let output_path = payload
        .get("output_path")
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .map(ToOwned::to_owned)
        .unwrap_or(default_output);
    let mut options = AcquisitionOptions::new(output_path);
    options.media_type = payload
        .get("media_type")
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .unwrap_or("application/octet-stream")
        .to_owned();
    if let Some(license) = payload.get("license").and_then(Value::as_str) {
        options.license = Some(license.to_owned());
    }
    options.durability = parse_durability(payload)?;
    options.transport = Some(parse_profile(payload)?);
    if let Some(expected) = payload.get("expected_content_id").and_then(Value::as_str) {
        options.expected_content_id = Some(
            ContentId::parse(expected).map_err(|error| format!("expected_content_id: {error}"))?,
        );
    }
    if let Some(peers) = payload.get("peers").and_then(Value::as_array) {
        for peer in peers {
            let text = peer
                .as_str()
                .ok_or_else(|| "peers entries must be host:port strings".to_owned())?;
            options.peers.push(
                text.parse()
                    .map_err(|_| format!("invalid peer address {text:?}"))?,
            );
        }
    }
    if let Some(trackers) = payload.get("trackers").and_then(Value::as_array) {
        for tracker in trackers {
            let text = tracker
                .as_str()
                .ok_or_else(|| "trackers entries must be strings".to_owned())?;
            options.trackers.push(text.to_owned());
        }
    }
    if let Some(webseeds) = payload.get("webseeds").and_then(Value::as_array) {
        for webseed in webseeds {
            let text = webseed
                .as_str()
                .ok_or_else(|| "webseeds entries must be strings".to_owned())?;
            options.webseeds.push(text.to_owned());
        }
    }
    if let Some(max_peers) = payload.get("max_peers").and_then(Value::as_u64) {
        options.max_peers = (max_peers as usize).clamp(1, 64);
    }
    if let Some(sources) = payload.get("independent_sources").and_then(Value::as_u64) {
        options.independent_sources = sources.min(u32::MAX as u64) as u32;
    }
    if let Some(seeders) = payload.get("seeders").and_then(Value::as_u64) {
        options.seeders = Some(seeders.min(u32::MAX as u64) as u32);
    }
    if let Some(health) = payload.get("source_health").and_then(Value::as_str) {
        options.source_health = health.to_owned();
    }
    Ok(options)
}

fn handle_add(manager: &AcquisitionManager, payload: &Value) -> Result<Value, String> {
    let magnet_uri = required_str(payload, "magnet_uri")?;
    if !magnet_uri.starts_with("magnet:?") {
        return Err("magnet_uri must start with magnet:?".to_owned());
    }
    let options = build_options(payload, default_output_path(magnet_uri))?;
    let info_hash = fungos_torrent::parse_magnet(magnet_uri)
        .map_err(display_error)?
        .info_hash_hex();
    let outcome = manager
        .add_magnet_with_outcome(magnet_uri, options)
        .map_err(display_error)?;
    if !outcome.deduped {
        manager.start_pending().map_err(display_error)?;
    }
    let status = manager.status(&outcome.id).map_err(display_error)?;
    Ok(json!({
        "job_id": outcome.id,
        "info_hash": info_hash,
        "deduped": outcome.deduped,
        "requeued": outcome.requeued,
        "status": status,
    }))
}

/// Explicit `.torrent` add: base64 payload, same profile/durability
/// requirements as magnet add. The torrent's `url-list` webseeds and
/// announce trackers are carried by the library, so no metadata peer is
/// needed (the IA shape). Re-adding a Failed job requeues it merged.
fn handle_add_torrent(manager: &AcquisitionManager, payload: &Value) -> Result<Value, String> {
    let encoded = payload
        .get("torrent_base64")
        .or_else(|| payload.get("torrent_b64"))
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .ok_or_else(|| "torrent_base64 is required".to_owned())?;
    let bytes = decode_base64_capped(encoded, 16 * 1024 * 1024)?;
    let meta = fungos_torrent::parse_torrent(&bytes).map_err(display_error)?;
    let info_hash = meta.info_hash_hex();
    let default_output = format!("library/{}", clean_name(&meta.name, &info_hash));
    let options = build_options(payload, default_output)?;
    let outcome = manager
        .add_torrent_with_outcome(&bytes, options)
        .map_err(display_error)?;
    if !outcome.deduped {
        manager.start_pending().map_err(display_error)?;
    }
    let status = manager.status(&outcome.id).map_err(display_error)?;
    Ok(json!({
        "job_id": outcome.id,
        "info_hash": info_hash,
        "deduped": outcome.deduped,
        "requeued": outcome.requeued,
        "status": status,
    }))
}

fn clean_name(name: &str, fallback: &str) -> String {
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
    let cleaned = cleaned.trim_matches('.').trim_matches('_');
    if cleaned.is_empty() {
        fallback.to_owned()
    } else {
        cleaned.to_owned()
    }
}

/// Bounded standard-alphabet base64 decoder (no new dependency for one
/// verb). Rejects whitespace-padded, unpadded-length and oversize input.
fn decode_base64_capped(encoded: &str, max_bytes: usize) -> Result<Vec<u8>, String> {
    let encoded = encoded.trim();
    if encoded.is_empty() || !encoded.len().is_multiple_of(4) {
        return Err("torrent_base64 is not valid base64 length".to_owned());
    }
    if encoded.len() / 4 * 3 > max_bytes + 3 {
        return Err(format!("torrent_base64 exceeds {max_bytes} byte cap"));
    }
    fn value(byte: u8) -> Result<u32, String> {
        match byte {
            b'A'..=b'Z' => Ok(u32::from(byte - b'A')),
            b'a'..=b'z' => Ok(u32::from(byte - b'a') + 26),
            b'0'..=b'9' => Ok(u32::from(byte - b'0') + 52),
            b'+' => Ok(62),
            b'/' => Ok(63),
            _ => Err("torrent_base64 contains a non-base64 character".to_owned()),
        }
    }
    let bytes = encoded.as_bytes();
    let mut out = Vec::with_capacity(bytes.len() / 4 * 3);
    for (index, chunk) in bytes.chunks_exact(4).enumerate() {
        let last = (index + 1) * 4 == bytes.len();
        let padding = chunk.iter().filter(|byte| **byte == b'=').count();
        if padding > 0 && (!last || padding > 2 || chunk[..4 - padding].contains(&b'=')) {
            return Err("torrent_base64 has invalid padding".to_owned());
        }
        let mut acc = 0u32;
        for byte in &chunk[..4 - padding] {
            acc = (acc << 6) | value(*byte)?;
        }
        acc <<= 6 * padding;
        out.push((acc >> 16) as u8);
        if padding < 2 {
            out.push((acc >> 8) as u8);
        }
        if padding < 1 {
            out.push(acc as u8);
        }
    }
    if out.len() > max_bytes {
        return Err(format!("torrent_base64 exceeds {max_bytes} byte cap"));
    }
    Ok(out)
}

/// Explicit seed start. Either `id` (known job with metainfo) or
/// `torrent_base64` (held torrent registered without downloading).
/// `source_root` is the link-farm staging view; license/egress are
/// required and validated fail-closed by the engine.
fn handle_seed_start(
    paths: &RuntimePaths,
    manager: &AcquisitionManager,
    payload: &Value,
) -> Result<Value, String> {
    let source_root = required_str(payload, "source_root")?;
    let license = required_str(payload, "license")?;
    let egress = required_str(payload, "egress")?;
    let mut config = SeedConfig {
        listen_addr: paths.seed_listen_addr,
        ..SeedConfig::default()
    };
    if let Some(overrides) = payload.get("config") {
        apply_seed_config(&mut config, overrides)?;
    }
    let trackers = payload
        .get("trackers")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(Value::as_str)
                .map(ToOwned::to_owned)
                .collect()
        })
        .unwrap_or_default();
    let request = SeedRequest {
        source_root: PathBuf::from(source_root),
        license: license.to_owned(),
        egress: egress.to_owned(),
        terms_gated: payload
            .get("terms_gated")
            .and_then(Value::as_bool)
            .unwrap_or(false),
        trackers,
        config,
    };
    let receipt = if let Some(encoded) = payload
        .get("torrent_base64")
        .or_else(|| payload.get("torrent_b64"))
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
    {
        let bytes = decode_base64_capped(encoded, 16 * 1024 * 1024)?;
        let meta = fungos_torrent::parse_torrent(&bytes).map_err(display_error)?;
        let output = payload
            .get("output_path")
            .and_then(Value::as_str)
            .map(ToOwned::to_owned)
            .unwrap_or_else(|| {
                format!("library/{}", clean_name(&meta.name, &meta.info_hash_hex()))
            });
        manager
            .seed_start_torrent(&bytes, AcquisitionOptions::new(output), request)
            .map_err(display_error)?
    } else {
        let id = required_str(payload, "id")?;
        manager.seed_start(id, request).map_err(display_error)?
    };
    Ok(json!({"receipt": receipt}))
}

fn apply_seed_config(config: &mut SeedConfig, overrides: &Value) -> Result<(), String> {
    let get_u64 = |key: &str| overrides.get(key).and_then(Value::as_u64);
    if let Some(addr) = overrides.get("listen_addr").and_then(Value::as_str) {
        config.listen_addr = addr
            .parse()
            .map_err(|_| format!("seed listen_addr invalid: {addr:?}"))?;
    }
    if let Some(value) = get_u64("max_peers") {
        config.max_peers = value as usize;
    }
    if let Some(value) = get_u64("max_unchoked") {
        config.max_unchoked = value as usize;
    }
    if let Some(value) = get_u64("aggregate_upload_bps") {
        config.aggregate_upload_bps = value;
    }
    if let Some(value) = get_u64("per_torrent_upload_bps") {
        config.per_torrent_upload_bps = value;
    }
    if let Some(value) = get_u64("per_peer_upload_bps") {
        config.per_peer_upload_bps = value;
    }
    if let Some(value) = get_u64("max_uploaded_bytes") {
        config.max_uploaded_bytes = value;
    }
    if let Some(value) = get_u64("max_duration_secs") {
        config.max_duration_secs = value;
    }
    if let Some(value) = get_u64("disk_limit_percent") {
        config.disk_limit_percent = value.min(255) as u8;
    }
    if let Some(value) = get_u64("announce_interval_secs") {
        config.announce_interval_secs = value;
    }
    if let Some(value) = overrides.get("verify_pieces").and_then(Value::as_bool) {
        config.verify_pieces = value;
    }
    if let Some(value) = overrides.get("dial_tracker_peers").and_then(Value::as_bool) {
        config.dial_tracker_peers = value;
    }
    Ok(())
}

fn handle_seed_control(
    manager: &AcquisitionManager,
    method: &str,
    payload: &Value,
) -> Result<Value, String> {
    let id = required_str(payload, "id")?;
    let receipt = match method {
        "seed_pause" => manager.seed_pause(id).map_err(display_error)?,
        "seed_stop" => manager.seed_stop(id).map_err(display_error)?,
        _ => return Err(format!("unknown seed method: {method}")),
    };
    Ok(
        json!({"job_id": id, "receipt": receipt, "status": manager.status(id).map_err(display_error)?}),
    )
}

fn handle_control(
    manager: &AcquisitionManager,
    method: &str,
    payload: &Value,
) -> Result<Value, String> {
    if method == "start_pending" {
        let started = manager.start_pending().map_err(display_error)?;
        return Ok(json!({"started": started, "jobs": manager.list().map_err(display_error)?}));
    }
    let id = required_str(payload, "id")?;
    match method {
        "pause" => manager.pause(id).map_err(display_error)?,
        "resume" => manager.resume(id).map_err(display_error)?,
        "cancel" => manager.cancel(id).map_err(display_error)?,
        _ => return Err(format!("unknown control method: {method}")),
    }
    if method == "resume" {
        let _ = manager.start_pending();
    }
    let status = manager.status(id).map_err(display_error)?;
    Ok(json!({"job_id": id, "status": status}))
}

fn request_daemon(paths: &RuntimePaths, method: &str, payload: Value) -> Result<Value, String> {
    fs::create_dir_all(&paths.state_root).map_err(|error| error.to_string())?;
    let request = json!({"method": method, "payload": payload});
    if let Some(response) = try_send(&paths.socket_path, &request)? {
        return Ok(response);
    }
    spawn_daemon(paths, &request)
}

fn try_send(socket_path: &Path, request: &Value) -> Result<Option<Value>, String> {
    let mut stream = match UnixStream::connect(socket_path) {
        Ok(stream) => stream,
        Err(_) => return Ok(None),
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(30)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(10)));
    let line = serde_json::to_string(request).map_err(|error| error.to_string())?;
    stream
        .write_all(format!("{line}\n").as_bytes())
        .map_err(|error| format!("daemon write: {error}"))?;
    let mut reader = BufReader::new(stream);
    let mut response = String::new();
    reader
        .read_line(&mut response)
        .map_err(|error| format!("daemon read: {error}"))?;
    if response.trim().is_empty() {
        return Err("daemon closed without a response".to_owned());
    }
    let value: Value =
        serde_json::from_str(&response).map_err(|error| format!("daemon response: {error}"))?;
    if value.get("ok").and_then(Value::as_bool) == Some(true) {
        Ok(Some(value.get("payload").cloned().unwrap_or(Value::Null)))
    } else {
        Err(value
            .get("message")
            .and_then(Value::as_str)
            .or_else(|| value.get("error").and_then(Value::as_str))
            .unwrap_or("daemon refused the request")
            .to_owned())
    }
}

fn spawn_daemon(paths: &RuntimePaths, request: &Value) -> Result<Value, String> {
    if paths.socket_path.exists() {
        let _ = fs::remove_file(&paths.socket_path);
    }
    let executable = std::env::current_exe().map_err(|error| format!("current_exe: {error}"))?;
    let log_path = paths.state_root.join("daemon.log");
    let log = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log_path)
        .map_err(|error| format!("open daemon log: {error}"))?;
    let log_err = log
        .try_clone()
        .map_err(|error| format!("clone daemon log: {error}"))?;
    Command::new(executable)
        .arg("--daemon")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::from(log_err))
        .spawn()
        .map_err(|error| format!("spawn acquisition daemon: {error}"))?;
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        if let Some(response) = try_send(&paths.socket_path, request)? {
            return Ok(response);
        }
        if Instant::now() >= deadline {
            return Err(format!(
                "acquisition daemon did not become ready at {}",
                paths.socket_path.display()
            ));
        }
        thread::sleep(Duration::from_millis(25));
    }
}

fn run_daemon() -> Result<(), String> {
    let paths = RuntimePaths::from_env()?;
    fs::create_dir_all(&paths.state_root).map_err(|error| error.to_string())?;
    if let Ok(stream) = UnixStream::connect(&paths.socket_path) {
        drop(stream);
        return Ok(());
    }
    let _ = fs::remove_file(&paths.socket_path);
    let listener = UnixListener::bind(&paths.socket_path)
        .map_err(|error| format!("bind {}: {error}", paths.socket_path.display()))?;
    listener
        .set_nonblocking(true)
        .map_err(|error| error.to_string())?;
    let manager = Arc::new(paths.manager()?);
    // Metrics exporter: resident while the daemon runs. With metrics
    // enabled (the default) the daemon does not idle-exit, so the
    // soil:metrics scrape target stays up between jobs.
    let _exporter = match paths.metrics_addr {
        Some(addr) => {
            let manager = Arc::clone(&manager);
            match MetricsExporter::start(addr, move || manager.metrics_text()) {
                Ok(exporter) => Some(exporter),
                Err(error) => {
                    eprintln!("soil-acquisition metrics exporter {addr}: {error}");
                    None
                }
            }
        }
        None => None,
    };
    // Crash recovery: seeders that were running resume; operator
    // pauses/stops never do.
    let resumed = manager.resume_seeds();
    if resumed > 0 {
        eprintln!("soil-acquisition resumed {resumed} seeder(s) after restart");
    }
    // Self-start: jobs restored as Queued from the durable queue must drain
    // on daemon boot, not wait for the next add/resume/start_pending verb.
    // The loop below clears `draining` once nothing is active.
    let mut draining = true;
    let mut last_activity = Instant::now();
    let mut last_checkpoint = Instant::now();
    let result = loop {
        match listener.accept() {
            Ok((stream, _)) => {
                last_activity = Instant::now();
                if let Err(error) = serve_request(&paths, &manager, stream, &mut draining) {
                    eprintln!("soil-acquisition request: {error}");
                }
            }
            Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {}
            Err(error) => break Err(format!("accept: {error}")),
        }
        if draining && let Err(error) = manager.start_pending() {
            eprintln!("soil-acquisition start_pending: {error}");
        }
        let statuses = manager.list().unwrap_or_default();
        let active = statuses.iter().any(|status| {
            matches!(
                status.phase,
                fungos_torrent::AcquisitionPhase::Queued
                    | fungos_torrent::AcquisitionPhase::FetchingMetadata
                    | fungos_torrent::AcquisitionPhase::Downloading
                    | fungos_torrent::AcquisitionPhase::Verifying
            )
        });
        if draining && !active {
            draining = false;
        }
        if last_checkpoint.elapsed() >= Duration::from_secs(30) {
            last_checkpoint = Instant::now();
            manager.persist_seed_states();
        }
        let resident = paths.metrics_addr.is_some() || manager.any_seeding();
        if !active && !resident && last_activity.elapsed() >= paths.idle_timeout {
            break Ok(());
        }
        thread::sleep(Duration::from_millis(25));
    };
    let _ = fs::remove_file(&paths.socket_path);
    result
}

fn serve_request(
    paths: &RuntimePaths,
    manager: &Arc<AcquisitionManager>,
    mut stream: UnixStream,
    draining: &mut bool,
) -> Result<(), String> {
    let _ = stream.set_read_timeout(Some(Duration::from_secs(30)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(10)));
    let mut raw = String::new();
    let mut reader = BufReader::new(stream.try_clone().map_err(|error| error.to_string())?);
    reader
        .read_line(&mut raw)
        .map_err(|error| format!("read request: {error}"))?;
    let response = match serde_json::from_str::<Value>(raw.trim()) {
        Ok(request) => {
            let method = request.get("method").and_then(Value::as_str).unwrap_or("");
            let payload = request.get("payload").cloned().unwrap_or_else(|| json!({}));
            let result = match method {
                "add" => {
                    let result = handle_add(manager, &payload);
                    if result.is_ok() {
                        *draining = true;
                    }
                    result
                }
                "add_torrent" => {
                    let result = handle_add_torrent(manager, &payload);
                    if result.is_ok() {
                        *draining = true;
                    }
                    result
                }
                "pause" | "resume" | "cancel" | "start_pending" => {
                    let result = handle_control(manager, method, &payload);
                    if result.is_ok() && matches!(method, "resume" | "start_pending") {
                        *draining = true;
                    }
                    result
                }
                "seed_start" => handle_seed_start(paths, manager, &payload),
                "seed_pause" | "seed_stop" => handle_seed_control(manager, method, &payload),
                "seed_status" => {
                    let id = payload.get("id").and_then(Value::as_str).unwrap_or("");
                    Ok(json!({"job_id": id, "receipt": manager.seed_receipt(id)}))
                }
                "status" => {
                    let id = payload.get("id").and_then(Value::as_str).unwrap_or("");
                    manager.status(id).map_err(display_error).and_then(to_value)
                }
                "list" => {
                    let mut jobs = manager.list().map_err(display_error)?;
                    jobs.sort_by(|a, b| {
                        b.updated_at_ms.cmp(&a.updated_at_ms).then(a.id.cmp(&b.id))
                    });
                    let limit = payload
                        .get("limit")
                        .and_then(Value::as_u64)
                        .unwrap_or(50)
                        .clamp(1, 200) as usize;
                    let total = jobs.len();
                    jobs.truncate(limit);
                    Ok(json!({"jobs": jobs, "total": total, "limit": limit}))
                }
                other => Err(format!("unknown daemon method: {other}")),
            };
            match result {
                Ok(payload) => json!({"ok": true, "payload": payload}),
                Err(message) => json!({"ok": false, "error": "denied", "message": message}),
            }
        }
        Err(error) => json!({"ok": false, "error": "invalid", "message": error.to_string()}),
    };
    let line = serde_json::to_string(&response).map_err(|error| error.to_string())?;
    stream
        .write_all(format!("{line}\n").as_bytes())
        .map_err(|error| format!("write response: {error}"))?;
    Ok(())
}

// Keep AcquisitionStatus referenced so serde stays in the binary dependency
// graph even when the compiler can infer JSON via ToValue; this is also a
// compile-time check that status remains serializable for MCP payloads.
#[allow(dead_code)]
fn _status_is_serializable(status: &AcquisitionStatus) -> Result<String, serde_json::Error> {
    serde_json::to_string(status)
}

#[cfg(test)]
mod tests {
    use super::decode_base64_capped;

    #[test]
    fn decode_base64_capped_round_trips_and_rejects_bad_input() {
        assert_eq!(decode_base64_capped("aGVsbG8=", 16).unwrap(), b"hello");
        assert_eq!(decode_base64_capped("aGk=", 16).unwrap(), b"hi");
        assert_eq!(decode_base64_capped("aA==", 16).unwrap(), b"h");
        assert!(decode_base64_capped("aGVsbG8", 16).is_err());
        assert!(decode_base64_capped("aGVs bG8=", 16).is_err());
        assert!(decode_base64_capped("aGVsbG8=", 4).is_err());
        assert!(decode_base64_capped("====", 16).is_err());
    }
}
