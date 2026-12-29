//! Aggregate Prometheus metrics for acquisition + seeding.
//!
//! Exactly the bounded series the gauges surface consumes. Counters are
//! monotonic within a process (Prometheus `rate()` handles resets across
//! restarts); labels are bounded enums only — never infohash, torrent name,
//! peer address, or file path. No peer identity is retained anywhere here.

use std::{
    io::{Read, Write},
    net::{SocketAddr, TcpListener, TcpStream},
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering},
    },
    thread,
    time::Duration,
};

use crate::{AcquisitionPhase, transport::TransportProfile};

/// Bounded egress-profile label values for `acquisition_egress_bytes_total`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum EgressProfile {
    /// Direct clearnet, explicitly labelled by the operator.
    ClearnetExplicit,
    /// Protected tunnel profile (VPN).
    Vpn,
    /// Overlay (Mycelium) profile.
    Overlay,
}

impl EgressProfile {
    pub fn label(self) -> &'static str {
        match self {
            Self::ClearnetExplicit => "clearnet-explicit",
            Self::Vpn => "vpn",
            Self::Overlay => "overlay",
        }
    }

    pub fn all() -> [Self; 3] {
        [Self::ClearnetExplicit, Self::Vpn, Self::Overlay]
    }

    fn index(self) -> usize {
        match self {
            Self::ClearnetExplicit => 0,
            Self::Vpn => 1,
            Self::Overlay => 2,
        }
    }

    /// Map a transport profile onto the bounded egress enum. Direct is
    /// clearnet; a protected profile is VPN unless its label names the
    /// overlay. The label text itself never reaches a metric.
    pub fn from_transport(profile: &TransportProfile) -> Self {
        match profile {
            TransportProfile::Direct => Self::ClearnetExplicit,
            TransportProfile::Protected(protected) => {
                let label = protected.label.to_ascii_lowercase();
                if label.contains("overlay") || label.contains("mycelium") {
                    Self::Overlay
                } else {
                    Self::Vpn
                }
            }
        }
    }
}

/// Process-wide aggregate counters. Download bytes count hash-verified
/// pieces only; upload bytes count blocks actually served to peers.
#[derive(Debug, Default)]
pub struct Metrics {
    download_bytes: AtomicU64,
    upload_bytes: AtomicU64,
    egress_bytes: [AtomicU64; 3],
}

impl Metrics {
    pub fn new() -> Arc<Self> {
        Arc::new(Self::default())
    }

    pub fn record_download(&self, bytes: u64, egress: EgressProfile) {
        self.download_bytes.fetch_add(bytes, Ordering::SeqCst);
        self.egress_bytes[egress.index()].fetch_add(bytes, Ordering::SeqCst);
    }

    pub fn record_upload(&self, bytes: u64, egress: EgressProfile) {
        self.upload_bytes.fetch_add(bytes, Ordering::SeqCst);
        self.egress_bytes[egress.index()].fetch_add(bytes, Ordering::SeqCst);
    }

    pub fn download_bytes(&self) -> u64 {
        self.download_bytes.load(Ordering::SeqCst)
    }

    pub fn upload_bytes(&self) -> u64 {
        self.upload_bytes.load(Ordering::SeqCst)
    }

    pub fn egress_bytes(&self, profile: EgressProfile) -> u64 {
        self.egress_bytes[profile.index()].load(Ordering::SeqCst)
    }

    /// Render the exact exposition. `jobs` is (phase, count) pairs; every
    /// known state is emitted (0 when absent) so gauges never go missing
    /// for a state that merely has no jobs right now.
    pub fn render(
        &self,
        peers_connected: usize,
        seeding: bool,
        jobs: &[(AcquisitionPhase, usize)],
    ) -> String {
        let mut out = String::with_capacity(1024);
        out.push_str(
            "# HELP fungos_torrent_download_bytes_total Hash-verified piece bytes downloaded.\n",
        );
        out.push_str("# TYPE fungos_torrent_download_bytes_total counter\n");
        out.push_str(&format!(
            "fungos_torrent_download_bytes_total {}\n",
            self.download_bytes()
        ));
        out.push_str(
            "# HELP fungos_torrent_upload_bytes_total Piece bytes served to peers while seeding.\n",
        );
        out.push_str("# TYPE fungos_torrent_upload_bytes_total counter\n");
        out.push_str(&format!(
            "fungos_torrent_upload_bytes_total {}\n",
            self.upload_bytes()
        ));
        out.push_str("# HELP fungos_torrent_peers_connected Peers currently connected across all jobs (download workers, webseed workers, and seed peers).\n");
        out.push_str("# TYPE fungos_torrent_peers_connected gauge\n");
        out.push_str(&format!(
            "fungos_torrent_peers_connected {peers_connected}\n"
        ));
        out.push_str("# HELP acquisition_jobs Acquisition jobs by state.\n");
        out.push_str("# TYPE acquisition_jobs gauge\n");
        for phase in AcquisitionPhase::all() {
            let count = jobs
                .iter()
                .find(|(candidate, _)| *candidate == phase)
                .map(|(_, count)| *count)
                .unwrap_or(0);
            out.push_str(&format!(
                "acquisition_jobs{{state=\"{}\"}} {count}\n",
                phase.label()
            ));
        }
        out.push_str(
            "# HELP acquisition_seeding 1 while at least one torrent is seeding, else 0.\n",
        );
        out.push_str("# TYPE acquisition_seeding gauge\n");
        out.push_str(&format!("acquisition_seeding {}\n", u8::from(seeding)));
        out.push_str("# HELP acquisition_egress_bytes_total Downloaded plus uploaded bytes by bounded egress profile.\n");
        out.push_str("# TYPE acquisition_egress_bytes_total counter\n");
        for profile in EgressProfile::all() {
            out.push_str(&format!(
                "acquisition_egress_bytes_total{{profile=\"{}\"}} {}\n",
                profile.label(),
                self.egress_bytes(profile)
            ));
        }
        out
    }
}

/// Handle for a running `/metrics` scrape endpoint.
pub struct MetricsExporter {
    addr: SocketAddr,
    stop: Arc<AtomicBool>,
    thread: Option<thread::JoinHandle<()>>,
}

impl MetricsExporter {
    /// Bind and serve `GET /metrics` on a background thread. The render
    /// closure is called per scrape so gauges are always current.
    pub fn start<F>(addr: SocketAddr, render: F) -> Result<Self, std::io::Error>
    where
        F: Fn() -> String + Send + Sync + 'static,
    {
        let listener = TcpListener::bind(addr)?;
        let addr = listener.local_addr()?;
        listener.set_nonblocking(true)?;
        let stop = Arc::new(AtomicBool::new(false));
        let stop_thread = Arc::clone(&stop);
        let render = Arc::new(render);
        let in_flight = Arc::new(AtomicUsize::new(0));
        let thread = thread::Builder::new()
            .name("acquisition-metrics".into())
            .spawn(move || {
                while !stop_thread.load(Ordering::SeqCst) {
                    match listener.accept() {
                        Ok((stream, _)) => {
                            if in_flight.fetch_add(1, Ordering::SeqCst) >= 16 {
                                in_flight.fetch_sub(1, Ordering::SeqCst);
                                continue;
                            }
                            let render = Arc::clone(&render);
                            let in_flight = Arc::clone(&in_flight);
                            thread::spawn(move || {
                                serve_scrape(stream, render.as_ref());
                                in_flight.fetch_sub(1, Ordering::SeqCst);
                            });
                        }
                        Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                            thread::sleep(Duration::from_millis(50));
                        }
                        Err(_) => break,
                    }
                }
            })?;
        Ok(Self {
            addr,
            stop,
            thread: Some(thread),
        })
    }

    pub fn addr(&self) -> SocketAddr {
        self.addr
    }
}

impl Drop for MetricsExporter {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

fn serve_scrape(stream: TcpStream, render: &(dyn Fn() -> String + Send + Sync)) {
    let mut stream = stream;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(5)));
    let mut request = [0u8; 1024];
    let read = stream.read(&mut request).unwrap_or(0);
    let request = String::from_utf8_lossy(&request[..read]);
    let mut parts = request.split_whitespace();
    let method = parts.next().unwrap_or("");
    let path = parts.next().unwrap_or("");
    let (status, content_type, body) =
        if method == "GET" && (path == "/metrics" || path.starts_with("/metrics?")) {
            (
                "200 OK",
                "text/plain; version=0.0.4; charset=utf-8",
                render(),
            )
        } else {
            (
                "404 Not Found",
                "text/plain; charset=utf-8",
                "not found\n".to_owned(),
            )
        };
    let response = format!(
        "HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    let _ = stream.write_all(response.as_bytes());
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn render_has_exact_bounded_series() {
        let metrics = Metrics::default();
        metrics.record_download(100, EgressProfile::ClearnetExplicit);
        metrics.record_upload(40, EgressProfile::ClearnetExplicit);
        metrics.record_download(7, EgressProfile::Vpn);
        let text = metrics.render(
            3,
            true,
            &[
                (AcquisitionPhase::Seeding, 1),
                (AcquisitionPhase::Complete, 4),
            ],
        );
        for expected in [
            "fungos_torrent_download_bytes_total 107",
            "fungos_torrent_upload_bytes_total 40",
            "fungos_torrent_peers_connected 3",
            "acquisition_jobs{state=\"seeding\"} 1",
            "acquisition_jobs{state=\"complete\"} 4",
            "acquisition_jobs{state=\"queued\"} 0",
            "acquisition_seeding 1",
            "acquisition_egress_bytes_total{profile=\"clearnet-explicit\"} 140",
            "acquisition_egress_bytes_total{profile=\"vpn\"} 7",
            "acquisition_egress_bytes_total{profile=\"overlay\"} 0",
        ] {
            assert!(text.contains(expected), "missing {expected} in:\n{text}");
        }
        // No unbounded labels: only state= and profile= may appear.
        for line in text.lines().filter(|line| line.contains('{')) {
            assert!(
                line.contains("{state=\"") || line.contains("{profile=\""),
                "unbounded label in {line}"
            );
        }
    }

    #[test]
    fn exporter_serves_metrics_and_404s_elsewhere() {
        let metrics = Metrics::new();
        metrics.record_upload(5, EgressProfile::ClearnetExplicit);
        let exporter = MetricsExporter::start("127.0.0.1:0".parse().unwrap(), move || {
            metrics.render(1, true, &[])
        })
        .unwrap();
        let body = http_get(exporter.addr(), "/metrics");
        assert!(
            body.contains("fungos_torrent_upload_bytes_total 5"),
            "{body}"
        );
        assert!(body.contains("acquisition_seeding 1"), "{body}");
        let missing = http_get(exporter.addr(), "/nope");
        assert!(missing.contains("404"), "{missing}");
    }

    fn http_get(addr: SocketAddr, path: &str) -> String {
        let mut stream = TcpStream::connect(addr).unwrap();
        stream
            .write_all(format!("GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n").as_bytes())
            .unwrap();
        let mut response = String::new();
        stream.read_to_string(&mut response).unwrap();
        response
    }
}
