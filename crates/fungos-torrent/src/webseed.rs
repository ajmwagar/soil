//! BEP 19 "GetRight" webseeds: HTTP(S) mirrors that serve torrent files by
//! path, fetched with piece-aligned `Range` requests.
//!
//! A webseed is a peer-equivalent worker in the manager's scheduler: it
//! claims pieces like a peer, assembles each piece from per-file range
//! requests (a piece may span files), and the piece is SHA-1 verified by
//! the caller before anything is written. Webseed bytes are never trusted
//! more than peer bytes.
//!
//! Egress is the job's transport profile, fail-closed, exactly like
//! trackers and peers: a protected profile verifies the tunnel and binds
//! the socket to the tunnel address, and refuses hostname webseeds rather
//! than leaking a lookup through the host resolver (a literal-IP webseed
//! under a protected profile still has to pass TLS verification for that
//! IP). Hostname webseeds under a protected profile need in-netns DNS,
//! which this adapter does not have; refusing is the honest state, never
//! a silent direct fallback. When the sidecar itself runs inside the
//! profile netns, the direct profile's sockets already egress there.
//!
//! Bounds: at most [`MAX_WEBSEEDS`] seeds per job, at most
//! [`MAX_WEBSEED_WORKERS`] concurrent webseed workers, one range request
//! per piece extent, a response body must be exactly the requested range
//! (a server that ignores `Range` and returns the whole file is refused,
//! not drained), at most five redirects, and no HTTPS-to-HTTP downgrade.

use std::{
    io::{BufRead, BufReader, Read, Write},
    net::{IpAddr, SocketAddr, TcpStream, ToSocketAddrs},
    sync::{Arc, OnceLock},
    time::{Duration, Instant},
};

use crate::{
    Error,
    metainfo::TorrentMeta,
    transport::{self, TransportProfile, TunnelProbe},
};

pub(crate) const MAX_WEBSEEDS: usize = 16;
pub(crate) const MAX_WEBSEED_WORKERS: usize = 4;
const MAX_URL_LEN: usize = 2048;
const MAX_HEADER_BYTES: usize = 64 * 1024;
const MAX_REDIRECTS: usize = 5;

/// Merge webseed lists (torrent `url-list`, magnet `ws=`, explicit
/// options) preserving preference order, deduplicated and capped.
pub(crate) fn merged_webseeds(groups: &[&[String]]) -> Vec<String> {
    let mut merged: Vec<String> = Vec::new();
    for group in groups {
        for seed in *group {
            let seed = seed.trim();
            if seed.is_empty() || seed.len() > MAX_URL_LEN {
                continue;
            }
            if !merged.iter().any(|known| known == seed) {
                merged.push(seed.to_owned());
            }
            if merged.len() >= MAX_WEBSEEDS {
                return merged;
            }
        }
    }
    merged
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Scheme {
    Http,
    Https,
}

impl Scheme {
    fn as_str(self) -> &'static str {
        match self {
            Scheme::Http => "http",
            Scheme::Https => "https",
        }
    }

    fn default_port(self) -> u16 {
        match self {
            Scheme::Http => 80,
            Scheme::Https => 443,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Url {
    scheme: Scheme,
    /// Hostname (lowercased) or IP literal text, without brackets.
    host: String,
    port: u16,
    path: String,
    query: Option<String>,
}

impl Url {
    fn parse(raw: &str) -> Result<Self, Error> {
        let raw = raw.trim();
        if raw.is_empty()
            || raw.len() > MAX_URL_LEN
            || raw
                .bytes()
                .any(|byte| byte.is_ascii_control() || byte == b' ')
        {
            return Err(Error::Transport(format!("invalid webseed URL {raw:?}")));
        }
        let (scheme, rest) = if let Some(rest) = strip_scheme(raw, "https://") {
            (Scheme::Https, rest)
        } else if let Some(rest) = strip_scheme(raw, "http://") {
            (Scheme::Http, rest)
        } else {
            return Err(Error::Unsupported(format!(
                "webseed URL is not http(s): {raw:?}"
            )));
        };
        let rest = rest.split('#').next().unwrap_or(rest);
        let (authority, tail) = match rest.find(['/', '?']) {
            Some(index) => (&rest[..index], &rest[index..]),
            None => (rest, ""),
        };
        if authority.is_empty() || authority.contains('@') {
            return Err(Error::Transport(format!(
                "webseed URL has no plain host: {raw:?}"
            )));
        }
        let (host, port) = parse_authority(authority, scheme, raw)?;
        if host.is_empty() {
            return Err(Error::Transport(format!(
                "webseed URL has no host: {raw:?}"
            )));
        }
        let (path, query) = match tail.split_once('?') {
            Some((path, query)) => (path.to_owned(), Some(query.to_owned())),
            None => (tail.to_owned(), None),
        };
        let path = if path.is_empty() {
            "/".to_owned()
        } else {
            path
        };
        let host = if host.parse::<IpAddr>().is_ok() {
            host
        } else {
            host.to_ascii_lowercase()
        };
        Ok(Self {
            scheme,
            host,
            port,
            path,
            query,
        })
    }

    /// Origin for logs and errors. Never the path or query: a signed
    /// webseed URL must not leak its signature into status or provenance
    /// error strings.
    fn origin(&self) -> String {
        format!("{}://{}:{}", self.scheme.as_str(), self.host, self.port)
    }

    fn authority(&self) -> String {
        if self.host.contains(':') {
            format!("[{}]:{}", self.host, self.port)
        } else {
            format!("{}:{}", self.host, self.port)
        }
    }

    fn request_target(&self) -> String {
        match &self.query {
            Some(query) => format!("{}?{}", self.path, query),
            None => self.path.clone(),
        }
    }

    fn same_origin(&self, other: &Url) -> bool {
        self.scheme == other.scheme && self.host == other.host && self.port == other.port
    }

    /// BEP 19 GetRight file URL for one torrent file.
    ///
    /// Single-file: a base ending in `/` is a directory and the file name
    /// is appended; otherwise the base is the file itself. Multi-file:
    /// the root directory name and the file's relative path are appended,
    /// unless the base already ends with the root name (the shape
    /// archive.org-style mirrors use), in which case only the relative
    /// path is appended.
    fn file_url(&self, meta: &TorrentMeta, file_index: usize) -> Url {
        let file = &meta.files[file_index];
        let path = if !meta.multi_file {
            if self.path.ends_with('/') {
                format!("{}{}", self.path, percent_encode_segment(&meta.file_name))
            } else {
                self.path.clone()
            }
        } else {
            let relative = file
                .path
                .iter()
                .map(|component| percent_encode_segment(component))
                .collect::<Vec<_>>()
                .join("/");
            let trimmed = self.path.trim_end_matches('/');
            let last_segment = trimmed.rsplit('/').next().unwrap_or("");
            let root = percent_encode_segment(&meta.file_name);
            if last_segment == root || last_segment == meta.file_name {
                format!("{trimmed}/{relative}")
            } else {
                format!("{trimmed}/{root}/{relative}")
            }
        };
        Url {
            scheme: self.scheme,
            host: self.host.clone(),
            port: self.port,
            path,
            query: self.query.clone(),
        }
    }

    fn resolve_redirect(&self, location: &str) -> Result<Url, Error> {
        let location = location.trim();
        if strip_scheme(location, "https://").is_some()
            || strip_scheme(location, "http://").is_some()
        {
            return Url::parse(location);
        }
        if let Some(rest) = location.strip_prefix("//") {
            return Url::parse(&format!("{}://{rest}", self.scheme.as_str()));
        }
        let (path, query) = match location.split_once('?') {
            Some((path, query)) => (path.to_owned(), Some(query.to_owned())),
            None => (location.to_owned(), None),
        };
        let path = if path.starts_with('/') {
            path
        } else if path.is_empty() {
            self.path.clone()
        } else {
            let directory = match self.path.rfind('/') {
                Some(index) => &self.path[..=index],
                None => "/",
            };
            format!("{directory}{path}")
        };
        Ok(Url {
            scheme: self.scheme,
            host: self.host.clone(),
            port: self.port,
            path,
            query,
        })
    }
}

fn strip_scheme<'a>(raw: &'a str, scheme: &str) -> Option<&'a str> {
    if raw.len() >= scheme.len() && raw[..scheme.len()].eq_ignore_ascii_case(scheme) {
        Some(&raw[scheme.len()..])
    } else {
        None
    }
}

fn parse_authority(authority: &str, scheme: Scheme, raw: &str) -> Result<(String, u16), Error> {
    if let Some(inner) = authority.strip_prefix('[') {
        let (host, after) = inner
            .split_once(']')
            .ok_or_else(|| Error::Transport(format!("bad IPv6 webseed host {raw:?}")))?;
        let port = if let Some(port) = after.strip_prefix(':') {
            parse_port(port, raw)?
        } else if after.is_empty() {
            scheme.default_port()
        } else {
            return Err(Error::Transport(format!("bad webseed authority {raw:?}")));
        };
        return Ok((host.to_owned(), port));
    }
    if let Some((host, port)) = authority.rsplit_once(':') {
        if host.contains(':') {
            return Err(Error::Transport(format!(
                "IPv6 webseed hosts must be bracketed: {raw:?}"
            )));
        }
        return Ok((host.to_owned(), parse_port(port, raw)?));
    }
    Ok((authority.to_owned(), scheme.default_port()))
}

fn parse_port(text: &str, raw: &str) -> Result<u16, Error> {
    let port = text
        .parse::<u16>()
        .map_err(|_| Error::Transport(format!("bad webseed port in {raw:?}")))?;
    if port == 0 {
        return Err(Error::Transport(format!("webseed port 0 in {raw:?}")));
    }
    Ok(port)
}

fn percent_encode_segment(segment: &str) -> String {
    let mut encoded = String::with_capacity(segment.len());
    for byte in segment.bytes() {
        match byte {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'.' | b'_' | b'~' => {
                encoded.push(byte as char);
            }
            _ => {
                encoded.push_str(&format!("%{byte:02X}"));
            }
        }
    }
    encoded
}

enum Stream {
    Plain(TcpStream),
    Tls(Box<rustls::StreamOwned<rustls::ClientConnection, TcpStream>>),
}

impl Stream {
    fn tcp(&self) -> &TcpStream {
        match self {
            Stream::Plain(tcp) => tcp,
            Stream::Tls(tls) => tls.get_ref(),
        }
    }
}

impl Read for Stream {
    fn read(&mut self, buffer: &mut [u8]) -> std::io::Result<usize> {
        match self {
            Stream::Plain(tcp) => tcp.read(buffer),
            Stream::Tls(tls) => tls.read(buffer),
        }
    }
}

impl Write for Stream {
    fn write(&mut self, buffer: &[u8]) -> std::io::Result<usize> {
        match self {
            Stream::Plain(tcp) => tcp.write(buffer),
            Stream::Tls(tls) => tls.write(buffer),
        }
    }

    fn flush(&mut self) -> std::io::Result<()> {
        match self {
            Stream::Plain(tcp) => tcp.flush(),
            Stream::Tls(tls) => tls.flush(),
        }
    }
}

struct Conn {
    origin: Url,
    reader: BufReader<Stream>,
}

enum Outcome {
    Body { bytes: Vec<u8>, reusable: bool },
    Redirect { location: String },
}

/// One webseed mirror with a reusable keep-alive connection. The manager
/// runs one client per webseed worker thread.
pub(crate) struct WebSeedClient {
    base: Url,
    conn: Option<Conn>,
}

impl WebSeedClient {
    pub(crate) fn new(raw: &str) -> Result<Self, Error> {
        Ok(Self {
            base: Url::parse(raw)?,
            conn: None,
        })
    }

    pub(crate) fn origin(&self) -> String {
        self.base.origin()
    }

    /// Fetch one whole piece as per-file range requests aligned to the
    /// piece extents. The caller hash-verifies before writing, exactly
    /// as for a peer piece.
    #[allow(clippy::too_many_arguments)]
    pub(crate) fn fetch_piece(
        &mut self,
        meta: &TorrentMeta,
        index: usize,
        profile: &TransportProfile,
        probe: &dyn TunnelProbe,
        connect_timeout: Duration,
        io_timeout: Duration,
        deadline: Instant,
    ) -> Result<Vec<u8>, Error> {
        let extents = meta.piece_extents(index);
        if extents.is_empty() {
            return Err(Error::Internal(format!(
                "webseed piece {index} has no file extents"
            )));
        }
        let mut piece = vec![0u8; meta.piece_size(index)];
        for extent in extents {
            let url = self.base.file_url(meta, extent.file_index);
            let bytes = self.fetch_range(
                &url,
                extent.file_offset,
                extent.length,
                profile,
                probe,
                connect_timeout,
                io_timeout,
                deadline,
            )?;
            piece[extent.piece_offset..extent.piece_offset + extent.length].copy_from_slice(&bytes);
        }
        Ok(piece)
    }

    #[allow(clippy::too_many_arguments)]
    fn fetch_range(
        &mut self,
        initial: &Url,
        start: u64,
        length: usize,
        profile: &TransportProfile,
        probe: &dyn TunnelProbe,
        connect_timeout: Duration,
        io_timeout: Duration,
        deadline: Instant,
    ) -> Result<Vec<u8>, Error> {
        let mut url = initial.clone();
        for _ in 0..=MAX_REDIRECTS {
            self.ensure_conn(&url, profile, probe, connect_timeout, io_timeout)?;
            match self.request_once(&url, start, length, io_timeout, deadline) {
                Ok(Outcome::Body { bytes, reusable }) => {
                    if !reusable {
                        self.conn = None;
                    }
                    return Ok(bytes);
                }
                Ok(Outcome::Redirect { location }) => {
                    self.conn = None;
                    let next = url.resolve_redirect(&location)?;
                    if url.scheme == Scheme::Https && next.scheme == Scheme::Http {
                        return Err(Error::Unsupported(format!(
                            "webseed {} redirects https to http; refusing downgrade",
                            url.origin()
                        )));
                    }
                    url = next;
                }
                Err(error) => {
                    self.conn = None;
                    return Err(error);
                }
            }
        }
        Err(Error::Transport(format!(
            "webseed {} exceeded {MAX_REDIRECTS} redirects",
            initial.origin()
        )))
    }

    fn ensure_conn(
        &mut self,
        url: &Url,
        profile: &TransportProfile,
        probe: &dyn TunnelProbe,
        connect_timeout: Duration,
        io_timeout: Duration,
    ) -> Result<(), Error> {
        if let Some(conn) = &self.conn
            && conn.origin.same_origin(url)
        {
            return Ok(());
        }
        self.conn = None;
        let stream = connect(url, profile, probe, connect_timeout, io_timeout)?;
        self.conn = Some(Conn {
            origin: url.clone(),
            reader: BufReader::with_capacity(16 * 1024, stream),
        });
        Ok(())
    }

    fn request_once(
        &mut self,
        url: &Url,
        start: u64,
        length: usize,
        io_timeout: Duration,
        deadline: Instant,
    ) -> Result<Outcome, Error> {
        let end = start + length as u64 - 1;
        let request = format!(
            "GET {} HTTP/1.1\r\nHost: {}\r\nRange: bytes={start}-{end}\r\n\
             Accept-Encoding: identity\r\nConnection: keep-alive\r\n\
             User-Agent: fungos-torrent webseed (BEP 19)\r\n\r\n",
            url.request_target(),
            url.authority()
        );
        let conn = self
            .conn
            .as_mut()
            .ok_or_else(|| Error::Internal("webseed request without connection".into()))?;
        set_deadline_timeout(conn.reader.get_ref(), io_timeout, deadline, url)?;
        conn.reader
            .get_mut()
            .write_all(request.as_bytes())
            .and_then(|()| conn.reader.get_mut().flush())
            .map_err(|error| io_error(url, "write request", error))?;

        let (status, headers) = read_headers(conn, url, io_timeout, deadline)?;
        if matches!(status, 301 | 302 | 303 | 307 | 308) {
            let location = header(&headers, "location").ok_or_else(|| {
                Error::Transport(format!(
                    "webseed {} returned {status} without Location",
                    url.origin()
                ))
            })?;
            return Ok(Outcome::Redirect {
                location: location.to_owned(),
            });
        }
        if status != 200 && status != 206 {
            return Err(Error::Transport(format!(
                "webseed {} returned HTTP {status} for range {start}-{end}",
                url.origin()
            )));
        }
        if status == 206
            && let Some(range) = header(&headers, "content-range")
        {
            verify_content_range(range, start, end, url)?;
        }
        let reusable = !header(&headers, "connection")
            .is_some_and(|value| value.eq_ignore_ascii_case("close"));
        let chunked = header(&headers, "transfer-encoding")
            .is_some_and(|value| value.to_ascii_lowercase().contains("chunked"));
        let bytes = if chunked {
            read_chunked(conn, length, url, io_timeout, deadline)?
        } else if let Some(content_length) = header(&headers, "content-length") {
            let content_length = content_length.trim().parse::<u64>().map_err(|_| {
                Error::Transport(format!(
                    "webseed {} returned bad Content-Length {content_length:?}",
                    url.origin()
                ))
            })?;
            if content_length != length as u64 {
                // A 200 whole-file body (Range ignored) lands here too:
                // refuse rather than drain an unbounded body per piece.
                return Err(Error::Transport(format!(
                    "webseed {} returned {content_length} bytes for a {length}-byte \
                     range request (HTTP {status}); refusing",
                    url.origin()
                )));
            }
            read_exact(conn, length, url, io_timeout, deadline)?
        } else if !reusable {
            // Close-delimited body: read to EOF, capped at the range size.
            read_to_eof_capped(conn, length, url, io_timeout, deadline)?
        } else {
            return Err(Error::Transport(format!(
                "webseed {} returned neither Content-Length nor chunked body",
                url.origin()
            )));
        };
        Ok(Outcome::Body { bytes, reusable })
    }
}

fn connect(
    url: &Url,
    profile: &TransportProfile,
    probe: &dyn TunnelProbe,
    connect_timeout: Duration,
    io_timeout: Duration,
) -> Result<Stream, Error> {
    let addresses: Vec<SocketAddr> = if let TransportProfile::Protected(protected) = profile {
        // Same rule as trackers: a hostname lookup would use the host
        // resolver before the tunnel can bind the socket. Protected
        // profiles require a literal webseed IP; no DNS leak, no direct
        // fallback. Hostname webseeds under a protected profile are
        // refused until in-netns DNS exists.
        probe.verify(protected)?;
        let ip = url.host.parse::<IpAddr>().map_err(|_| {
            Error::Transport(format!(
                "protected transport requires a literal webseed IP, got {:?}; \
                 hostname webseeds need in-netns DNS and are refused, not resolved direct",
                url.host
            ))
        })?;
        vec![SocketAddr::new(ip, url.port)]
    } else if let Ok(ip) = url.host.parse::<IpAddr>() {
        vec![SocketAddr::new(ip, url.port)]
    } else {
        (url.host.as_str(), url.port)
            .to_socket_addrs()
            .map_err(|error| Error::Transport(format!("resolve webseed {}: {error}", url.host)))?
            .take(8)
            .collect()
    };
    if addresses.is_empty() {
        return Err(Error::Transport(format!(
            "webseed {} resolved to no addresses",
            url.host
        )));
    }
    let mut last_error = None;
    for address in addresses {
        match transport::connect(profile, probe, address, connect_timeout) {
            Ok(tcp) => {
                tcp.set_read_timeout(Some(io_timeout))
                    .map_err(|error| io_error(url, "set read timeout", error))?;
                tcp.set_write_timeout(Some(io_timeout))
                    .map_err(|error| io_error(url, "set write timeout", error))?;
                if url.scheme == Scheme::Http {
                    return Ok(Stream::Plain(tcp));
                }
                let server_name = rustls::pki_types::ServerName::try_from(url.host.clone())
                    .map_err(|_| {
                        Error::Transport(format!(
                            "webseed host {:?} is not a valid TLS server name",
                            url.host
                        ))
                    })?;
                let connection =
                    rustls::ClientConnection::new(tls_config(), server_name).map_err(|error| {
                        Error::Transport(format!(
                            "webseed {} TLS setup failed: {error}",
                            url.origin()
                        ))
                    })?;
                return Ok(Stream::Tls(Box::new(rustls::StreamOwned::new(
                    connection, tcp,
                ))));
            }
            Err(error) => last_error = Some(error),
        }
    }
    Err(last_error.unwrap_or_else(|| {
        Error::Transport(format!("webseed {} has no usable address", url.origin()))
    }))
}

fn tls_config() -> Arc<rustls::ClientConfig> {
    static CONFIG: OnceLock<Arc<rustls::ClientConfig>> = OnceLock::new();
    CONFIG
        .get_or_init(|| {
            let mut roots = rustls::RootCertStore::empty();
            roots.extend(webpki_roots::TLS_SERVER_ROOTS.iter().cloned());
            Arc::new(
                rustls::ClientConfig::builder()
                    .with_root_certificates(roots)
                    .with_no_client_auth(),
            )
        })
        .clone()
}

fn set_deadline_timeout(
    stream: &Stream,
    io_timeout: Duration,
    deadline: Instant,
    url: &Url,
) -> Result<(), Error> {
    let remaining = deadline.saturating_duration_since(Instant::now());
    if remaining.is_zero() {
        return Err(Error::Timeout(format!(
            "webseed {} piece fetch deadline exceeded",
            url.origin()
        )));
    }
    stream
        .tcp()
        .set_read_timeout(Some(remaining.min(io_timeout)))
        .map_err(|error| io_error(url, "set read timeout", error))
}

fn read_headers(
    conn: &mut Conn,
    url: &Url,
    io_timeout: Duration,
    deadline: Instant,
) -> Result<(u16, Vec<(String, String)>), Error> {
    let mut total = 0usize;
    let mut status_line = String::new();
    loop {
        set_deadline_timeout(conn.reader.get_ref(), io_timeout, deadline, url)?;
        status_line.clear();
        let read = conn
            .reader
            .read_line(&mut status_line)
            .map_err(|error| io_error(url, "read status line", error))?;
        if read == 0 {
            return Err(Error::Transport(format!(
                "webseed {} closed the connection without a response",
                url.origin()
            )));
        }
        total += read;
        if total > MAX_HEADER_BYTES {
            return Err(Error::Transport(format!(
                "webseed {} response headers exceed {MAX_HEADER_BYTES} bytes",
                url.origin()
            )));
        }
        // Tolerate leading blank lines before the status line.
        if status_line.trim().is_empty() {
            continue;
        }
        break;
    }
    let status = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|code| code.parse::<u16>().ok())
        .ok_or_else(|| {
            Error::Transport(format!(
                "webseed {} returned a malformed status line",
                url.origin()
            ))
        })?;
    let mut headers = Vec::new();
    loop {
        set_deadline_timeout(conn.reader.get_ref(), io_timeout, deadline, url)?;
        let mut line = String::new();
        let read = conn
            .reader
            .read_line(&mut line)
            .map_err(|error| io_error(url, "read header", error))?;
        total += read;
        if total > MAX_HEADER_BYTES {
            return Err(Error::Transport(format!(
                "webseed {} response headers exceed {MAX_HEADER_BYTES} bytes",
                url.origin()
            )));
        }
        let line = line.trim_end_matches(['\r', '\n']);
        if line.is_empty() {
            break;
        }
        if let Some((name, value)) = line.split_once(':') {
            headers.push((name.trim().to_ascii_lowercase(), value.trim().to_owned()));
        }
    }
    Ok((status, headers))
}

fn header<'a>(headers: &'a [(String, String)], name: &str) -> Option<&'a str> {
    headers
        .iter()
        .find(|(key, _)| key == name)
        .map(|(_, value)| value.as_str())
}

fn verify_content_range(range: &str, start: u64, end: u64, url: &Url) -> Result<(), Error> {
    // `bytes <start>-<end>/<total|*>`
    let parsed = range
        .strip_prefix("bytes ")
        .and_then(|rest| rest.split_once('/'))
        .and_then(|(span, _total)| span.split_once('-'))
        .and_then(|(first, last)| {
            Some((
                first.trim().parse::<u64>().ok()?,
                last.trim().parse::<u64>().ok()?,
            ))
        });
    match parsed {
        Some((first, last)) if first == start && last == end => Ok(()),
        _ => Err(Error::Transport(format!(
            "webseed {} returned Content-Range {range:?} for requested {start}-{end}",
            url.origin()
        ))),
    }
}

fn read_exact(
    conn: &mut Conn,
    length: usize,
    url: &Url,
    io_timeout: Duration,
    deadline: Instant,
) -> Result<Vec<u8>, Error> {
    let mut bytes = vec![0u8; length];
    let mut filled = 0usize;
    while filled < length {
        set_deadline_timeout(conn.reader.get_ref(), io_timeout, deadline, url)?;
        let read = conn
            .reader
            .read(&mut bytes[filled..])
            .map_err(|error| io_error(url, "read body", error))?;
        if read == 0 {
            return Err(Error::Transport(format!(
                "webseed {} closed after {filled} of {length} range bytes",
                url.origin()
            )));
        }
        filled += read;
    }
    Ok(bytes)
}

fn read_chunked(
    conn: &mut Conn,
    length: usize,
    url: &Url,
    io_timeout: Duration,
    deadline: Instant,
) -> Result<Vec<u8>, Error> {
    let mut bytes = Vec::with_capacity(length);
    loop {
        set_deadline_timeout(conn.reader.get_ref(), io_timeout, deadline, url)?;
        let mut line = String::new();
        let read = conn
            .reader
            .read_line(&mut line)
            .map_err(|error| io_error(url, "read chunk size", error))?;
        if read == 0 {
            return Err(Error::Transport(format!(
                "webseed {} closed inside a chunked body",
                url.origin()
            )));
        }
        let size_text = line.trim().split(';').next().unwrap_or("");
        let size = usize::from_str_radix(size_text, 16).map_err(|_| {
            Error::Transport(format!(
                "webseed {} returned bad chunk size {size_text:?}",
                url.origin()
            ))
        })?;
        if size == 0 {
            // Trailers end at a blank line.
            loop {
                set_deadline_timeout(conn.reader.get_ref(), io_timeout, deadline, url)?;
                let mut trailer = String::new();
                let read = conn
                    .reader
                    .read_line(&mut trailer)
                    .map_err(|error| io_error(url, "read chunk trailer", error))?;
                if read == 0 || trailer.trim().is_empty() {
                    break;
                }
            }
            break;
        }
        if bytes.len() + size > length {
            return Err(Error::Transport(format!(
                "webseed {} chunked body exceeds the {length}-byte range",
                url.origin()
            )));
        }
        let chunk = read_exact(conn, size, url, io_timeout, deadline)?;
        bytes.extend_from_slice(&chunk);
        // Chunk data is followed by CRLF.
        let crlf = read_exact(conn, 2, url, io_timeout, deadline)?;
        if crlf != b"\r\n" {
            return Err(Error::Transport(format!(
                "webseed {} chunk is not CRLF terminated",
                url.origin()
            )));
        }
    }
    if bytes.len() != length {
        return Err(Error::Transport(format!(
            "webseed {} chunked body is {} bytes for a {length}-byte range",
            url.origin(),
            bytes.len()
        )));
    }
    Ok(bytes)
}

fn read_to_eof_capped(
    conn: &mut Conn,
    length: usize,
    url: &Url,
    io_timeout: Duration,
    deadline: Instant,
) -> Result<Vec<u8>, Error> {
    let mut bytes = Vec::with_capacity(length);
    let mut buffer = [0u8; 8192];
    loop {
        set_deadline_timeout(conn.reader.get_ref(), io_timeout, deadline, url)?;
        let read = conn
            .reader
            .read(&mut buffer)
            .map_err(|error| io_error(url, "read body", error))?;
        if read == 0 {
            break;
        }
        if bytes.len() + read > length {
            return Err(Error::Transport(format!(
                "webseed {} body exceeds the {length}-byte range",
                url.origin()
            )));
        }
        bytes.extend_from_slice(&buffer[..read]);
    }
    if bytes.len() != length {
        return Err(Error::Transport(format!(
            "webseed {} body is {} bytes for a {length}-byte range",
            url.origin(),
            bytes.len()
        )));
    }
    Ok(bytes)
}

fn io_error(url: &Url, context: &str, error: std::io::Error) -> Error {
    Error::Transport(format!("webseed {} {context}: {error}", url.origin()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::metainfo::TorrentFile;

    fn meta(multi_file: bool, file_name: &str, files: Vec<TorrentFile>) -> TorrentMeta {
        let total_length = files.iter().map(|file| file.length).sum();
        TorrentMeta {
            info_hash: [0; 20],
            info_bytes: Vec::new(),
            name: file_name.to_owned(),
            piece_length: 1024,
            pieces: Vec::new(),
            total_length,
            trackers: Vec::new(),
            webseeds: Vec::new(),
            file_name: file_name.to_owned(),
            multi_file,
            files,
        }
    }

    fn file(path: &[&str], length: u64, offset: u64) -> TorrentFile {
        TorrentFile {
            path: path.iter().map(|part| part.to_string()).collect(),
            length,
            offset,
        }
    }

    #[test]
    fn single_file_directory_base_appends_name_exact_base_does_not() {
        let meta = meta(false, "my file.bin", vec![file(&["my file.bin"], 10, 0)]);
        let directory = Url::parse("https://example.org/download/item/").unwrap();
        assert_eq!(
            directory.file_url(&meta, 0).request_target(),
            "/download/item/my%20file.bin"
        );
        let exact = Url::parse("https://example.org/files/abc123").unwrap();
        assert_eq!(exact.file_url(&meta, 0).request_target(), "/files/abc123");
    }

    #[test]
    fn multi_file_appends_root_and_relative_path() {
        let meta = meta(
            true,
            "bundle",
            vec![file(&["dir", "a.bin"], 4, 0), file(&["b.bin"], 2, 4)],
        );
        let base = Url::parse("https://archive.org/download/item/").unwrap();
        assert_eq!(
            base.file_url(&meta, 0).request_target(),
            "/download/item/bundle/dir/a.bin"
        );
        // Mirror already rooted at the torrent name: do not duplicate it.
        let rooted = Url::parse("https://archive.org/download/bundle/").unwrap();
        assert_eq!(
            rooted.file_url(&meta, 1).request_target(),
            "/download/bundle/b.bin"
        );
        let rooted_no_slash = Url::parse("https://archive.org/download/bundle").unwrap();
        assert_eq!(
            rooted_no_slash.file_url(&meta, 1).request_target(),
            "/download/bundle/b.bin"
        );
    }

    #[test]
    fn rejects_non_http_and_userinfo_webseeds() {
        assert!(Url::parse("ftp://example.org/file").is_err());
        assert!(Url::parse("https://user:pass@example.org/file").is_err());
        assert!(Url::parse("https://example.org:0/file").is_err());
        let parsed = Url::parse("HTTPS://Example.ORG:8443/a/b?sig=1#frag").unwrap();
        assert_eq!(parsed.host, "example.org");
        assert_eq!(parsed.port, 8443);
        assert_eq!(parsed.request_target(), "/a/b?sig=1");
        assert_eq!(parsed.origin(), "https://example.org:8443");
    }

    #[test]
    fn redirect_resolution() {
        let base = Url::parse("https://archive.org/download/item/file.bin").unwrap();
        assert_eq!(
            base.resolve_redirect("https://ia1.example.org/file.bin")
                .unwrap()
                .origin(),
            "https://ia1.example.org:443"
        );
        assert_eq!(
            base.resolve_redirect("/other/file.bin")
                .unwrap()
                .request_target(),
            "/other/file.bin"
        );
        assert_eq!(
            base.resolve_redirect("sibling.bin")
                .unwrap()
                .request_target(),
            "/download/item/sibling.bin"
        );
    }
}
