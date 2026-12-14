//! Torrent metainfo and magnet parsing. Only the fields this adapter uses are
//! interpreted; the raw `info` bytes are retained because the info hash is over
//! those bytes, not over a re-encoding.

use std::net::SocketAddr;

use sha1::{Digest, Sha1};

use crate::{Error, bencode, hex};

/// A parsed `.torrent` (BEP 3) or magnet-derived metainfo.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TorrentMeta {
    pub info_hash: [u8; 20],
    pub info_bytes: Vec<u8>,
    pub name: String,
    pub piece_length: u32,
    pub pieces: Vec<[u8; 20]>,
    pub total_length: u64,
    pub trackers: Vec<String>,
    /// The single file's name inside the payload, if this is a single-file
    /// torrent. Multi-file torrents are rejected before this is used.
    pub file_name: String,
}

impl TorrentMeta {
    pub fn parse(bytes: &[u8]) -> Result<Self, Error> {
        let root = bencode::parse(bytes)?;
        let info = root
            .get(b"info")
            .ok_or_else(|| Error::InvalidTorrent("missing info dictionary".into()))?;
        let info_bytes = bytes[info.start..info.end].to_vec();
        let info_hash = hash_info(&info_bytes);
        let trackers = trackers_from_root(&root);
        Self::from_info(info_bytes, info_hash, trackers, None)
    }

    pub fn from_info(
        info_bytes: Vec<u8>,
        info_hash: [u8; 20],
        mut trackers: Vec<String>,
        name_hint: Option<String>,
    ) -> Result<Self, Error> {
        let parsed = bencode::parse(&info_bytes)?;
        if parsed.as_dict().is_none() {
            return Err(Error::InvalidTorrent("info is not a dictionary".into()));
        }
        if parsed.get(b"files").is_some() {
            return Err(Error::Unsupported(
                "multi-file torrents are not supported by this first adapter".into(),
            ));
        }
        let piece_length = unsigned(parsed.get(b"piece length"), "piece length")?;
        let total_length = unsigned(parsed.get(b"length"), "length")?;
        let pieces_bytes = parsed
            .get(b"pieces")
            .and_then(bencode::Spanned::as_bytes)
            .ok_or_else(|| Error::InvalidTorrent("missing pieces".into()))?;
        if pieces_bytes.len() % 20 != 0 {
            return Err(Error::InvalidTorrent(
                "pieces length is not a multiple of 20".into(),
            ));
        }
        let pieces: Vec<[u8; 20]> = pieces_bytes
            .chunks_exact(20)
            .map(|chunk| {
                let mut hash = [0u8; 20];
                hash.copy_from_slice(chunk);
                hash
            })
            .collect();
        let expected_pieces = if total_length == 0 {
            0
        } else {
            total_length.div_ceil(u64::from(piece_length)) as usize
        };
        if pieces.len() != expected_pieces {
            return Err(Error::InvalidTorrent(format!(
                "{} piece hashes for {total_length} bytes at {piece_length}/piece",
                pieces.len()
            )));
        }
        let file_name = parsed
            .get(b"name.utf-8")
            .or_else(|| parsed.get(b"name"))
            .and_then(bencode::Spanned::as_bytes)
            .and_then(|bytes| std::str::from_utf8(bytes).ok())
            .map(ToOwned::to_owned)
            .or(name_hint)
            .ok_or_else(|| Error::InvalidTorrent("missing name".into()))?;
        let name = file_name.clone();
        trackers.sort();
        trackers.dedup();
        Ok(Self {
            info_hash,
            info_bytes,
            name,
            piece_length: u32::try_from(piece_length)
                .map_err(|_| Error::InvalidTorrent("piece length exceeds u32".into()))?,
            pieces,
            total_length,
            trackers,
            file_name,
        })
    }

    pub fn piece_count(&self) -> usize {
        self.pieces.len()
    }

    pub fn piece_size(&self, index: usize) -> usize {
        let offset = index as u64 * u64::from(self.piece_length);
        (self.total_length - offset).min(u64::from(self.piece_length)) as usize
    }

    pub fn info_hash_hex(&self) -> String {
        hex::encode(&self.info_hash)
    }

    pub fn verify_piece(&self, index: usize, bytes: &[u8]) -> bool {
        let Some(expected) = self.pieces.get(index) else {
            return false;
        };
        if bytes.len() != self.piece_size(index) {
            return false;
        }
        let actual = Sha1::digest(bytes);
        actual.as_slice() == expected
    }
}

fn trackers_from_root(root: &bencode::Spanned) -> Vec<String> {
    let mut trackers = Vec::new();
    if let Some(announce) = root.get(b"announce").and_then(bencode::Spanned::as_bytes)
        && let Ok(value) = std::str::from_utf8(announce)
    {
        trackers.push(value.to_owned());
    }
    if let Some(bencode::Value::List(list)) = root.get(b"announce-list").map(|value| &value.value) {
        for tier in list {
            let bencode::Value::List(tier) = &tier.value else {
                continue;
            };
            for tracker in tier {
                if let Some(bytes) = tracker.as_bytes()
                    && let Ok(value) = std::str::from_utf8(bytes)
                {
                    trackers.push(value.to_owned());
                }
            }
        }
    }
    trackers
}

fn unsigned(value: Option<&bencode::Spanned>, field: &str) -> Result<u64, Error> {
    let Some(bencode::Value::Int(value)) = value.map(|value| &value.value) else {
        return Err(Error::InvalidTorrent(format!("{field} is not an integer")));
    };
    u64::try_from(*value)
        .map_err(|_| Error::InvalidTorrent(format!("{field} is negative or too large")))
}

fn hash_info(info_bytes: &[u8]) -> [u8; 20] {
    let mut hash = [0u8; 20];
    hash.copy_from_slice(Sha1::digest(info_bytes).as_slice());
    hash
}

/// A parsed magnet link. Metadata may be absent; `info_hash` is always present.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Magnet {
    pub uri: String,
    pub info_hash: [u8; 20],
    pub display_name: Option<String>,
    pub trackers: Vec<String>,
    pub peers: Vec<SocketAddr>,
}

impl Magnet {
    pub fn parse(uri: &str) -> Result<Self, Error> {
        let Some(query) = uri.strip_prefix("magnet:?") else {
            return Err(Error::InvalidMagnet("not a magnet URI".into()));
        };
        let mut info_hash = None;
        let mut display_name = None;
        let mut trackers = Vec::new();
        let mut peers = Vec::new();
        for pair in query.split('&') {
            let (key, value) = pair.split_once('=').unwrap_or((pair, ""));
            let value = percent_decode(value)?;
            match key {
                "xt" => {
                    let value = String::from_utf8(value)
                        .map_err(|_| Error::InvalidMagnet("xt is not utf-8".into()))?;
                    info_hash = Some(parse_btih(&value)?);
                }
                "dn" => {
                    display_name = Some(
                        String::from_utf8(value)
                            .map_err(|_| Error::InvalidMagnet("dn is not utf-8".into()))?,
                    );
                }
                "tr" => {
                    trackers.push(
                        String::from_utf8(value)
                            .map_err(|_| Error::InvalidMagnet("tr is not utf-8".into()))?,
                    );
                }
                "x.pe" => {
                    let text = String::from_utf8(value)
                        .map_err(|_| Error::InvalidMagnet("x.pe is not utf-8".into()))?;
                    if let Ok(addr) = text.parse::<SocketAddr>() {
                        peers.push(addr);
                    }
                }
                _ => {}
            }
        }
        trackers.sort();
        trackers.dedup();
        peers.sort();
        peers.dedup();
        Ok(Self {
            uri: uri.to_owned(),
            info_hash: info_hash.ok_or_else(|| Error::InvalidMagnet("missing urn:btih".into()))?,
            display_name,
            trackers,
            peers,
        })
    }

    pub fn info_hash_hex(&self) -> String {
        hex::encode(&self.info_hash)
    }
}

fn parse_btih(value: &str) -> Result<[u8; 20], Error> {
    let Some(hash) = value.strip_prefix("urn:btih:") else {
        return Err(Error::InvalidMagnet("xt is not urn:btih".into()));
    };
    if hash.len() == 40 {
        return hex::decode_20(hash);
    }
    if hash.len() == 32 {
        return base32_decode_20(hash);
    }
    Err(Error::InvalidMagnet(
        "btih must be 40 hex or 32 base32".into(),
    ))
}

fn percent_decode(value: &str) -> Result<Vec<u8>, Error> {
    let bytes = value.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        match bytes[index] {
            b'%' => {
                let high = *bytes
                    .get(index + 1)
                    .ok_or_else(|| Error::InvalidMagnet("truncated percent escape".into()))?;
                let low = *bytes
                    .get(index + 2)
                    .ok_or_else(|| Error::InvalidMagnet("truncated percent escape".into()))?;
                out.push((hex_value(high)? << 4) | hex_value(low)?);
                index += 3;
            }
            b'+' => {
                out.push(b' ');
                index += 1;
            }
            byte => {
                out.push(byte);
                index += 1;
            }
        }
    }
    Ok(out)
}

fn hex_value(byte: u8) -> Result<u8, Error> {
    match byte {
        b'0'..=b'9' => Ok(byte - b'0'),
        b'a'..=b'f' => Ok(byte - b'a' + 10),
        b'A'..=b'F' => Ok(byte - b'A' + 10),
        _ => Err(Error::InvalidMagnet("invalid percent escape".into())),
    }
}

fn base32_decode_20(value: &str) -> Result<[u8; 20], Error> {
    const ALPHABET: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
    let mut bits = 0u64;
    let mut bit_count = 0u32;
    let mut out = Vec::with_capacity(20);
    for byte in value.bytes() {
        let digit = ALPHABET
            .iter()
            .position(|candidate| *candidate == byte.to_ascii_uppercase())
            .ok_or_else(|| Error::InvalidMagnet("invalid base32".into()))?
            as u64;
        bits = (bits << 5) | digit;
        bit_count += 5;
        while bit_count >= 8 {
            out.push((bits >> (bit_count - 8)) as u8);
            bit_count -= 8;
        }
    }
    out.try_into()
        .map_err(|_| Error::InvalidMagnet("base32 did not decode to 20 bytes".into()))
}

#[cfg(test)]
mod tests {
    use super::*;

    const INFO: &[u8] = b"d6:lengthi3e4:name4:test12:piece lengthi2e6:pieces40:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaae";

    fn torrent_bytes() -> Vec<u8> {
        let mut bytes = b"d8:announce22:http://127.0.0.1/track4:info".to_vec();
        bytes.extend_from_slice(INFO);
        bytes.push(b'e');
        bytes
    }

    #[test]
    fn parses_a_single_file_torrent() {
        let meta = TorrentMeta::parse(&torrent_bytes()).unwrap();
        assert_eq!(meta.name, "test");
        assert_eq!(meta.total_length, 3);
        assert_eq!(meta.piece_count(), 2);
        assert_eq!(meta.trackers, vec!["http://127.0.0.1/track"]);
        assert_eq!(meta.piece_size(1), 1);
    }

    #[test]
    fn parses_hex_and_base32_magnets() {
        let hash = "0123456789abcdef0123456789abcdef01234567";
        let magnet = Magnet::parse(&format!(
            "magnet:?xt=urn:btih:{hash}&dn=hello%20world&tr=http%3A%2F%2Ft"
        ))
        .unwrap();
        assert_eq!(magnet.info_hash_hex(), hash);
        assert_eq!(magnet.display_name.as_deref(), Some("hello world"));
        assert_eq!(magnet.trackers, vec!["http://t"]);

        let base32 = "AERUKZ4JVPG66AJDIVTYTK6N54ASGRLH";
        let magnet = Magnet::parse(&format!("magnet:?xt=urn:btih:{base32}")).unwrap();
        assert_eq!(magnet.info_hash, hex::decode_20(hash).unwrap());
    }

    #[test]
    fn rejects_multi_file_torrents() {
        let info = b"d5:filesld6:lengthi1e4:pathl1:aeee4:name1:x12:piece lengthi1e6:pieces0:e";
        let meta = TorrentMeta::from_info(info.to_vec(), [0; 20], Vec::new(), None);
        assert!(matches!(meta, Err(Error::Unsupported(_))));
    }
}
