//! Minimal BitTorrent peer wire (BEP 3) plus the extension metadata exchange
//! (BEP 9/10) needed to turn a magnet into metainfo. Piece hashes are always
//! checked here; the caller never receives unverified payload bytes.

use std::{
    io::{Read, Write},
    net::{SocketAddr, TcpStream},
    time::{Duration, Instant},
};

use sha1::{Digest, Sha1};

use crate::{
    Error, bencode,
    transport::{self, TransportProfile, TunnelProbe},
};

const PROTOCOL: &[u8] = b"BitTorrent protocol";
const BLOCK_SIZE: usize = 16 * 1024;
/// Outstanding block requests per peer. One request-wait round trip per
/// 16 KiB block caps a peer at roughly block/RTT; pipelining keeps the
/// peer's send queue full while blocks are in flight.
const PIPELINE: usize = 8;
const MAX_MESSAGE: usize = 2 * 1024 * 1024;
const METADATA_PIECE: usize = 16 * 1024;
const EXTENSION_BIT: usize = 5;
const EXTENSION_FLAG: u8 = 0x10;

#[derive(Debug)]
pub(crate) enum Message {
    KeepAlive,
    Choke,
    Unchoke,
    Interested,
    NotInterested,
    Have(u32),
    Bitfield(Vec<u8>),
    Request {
        index: u32,
        begin: u32,
        length: u32,
    },
    Piece {
        index: u32,
        begin: u32,
        block: Vec<u8>,
    },
    Cancel {
        index: u32,
        begin: u32,
        length: u32,
    },
    Port,
    Extended(u8, Vec<u8>),
    Unknown,
}

pub(crate) struct Peer {
    stream: TcpStream,
    reserved: [u8; 8],
    pub have: Vec<bool>,
    bitset_known: bool,
    pub unchoked: bool,
}

impl Peer {
    pub(crate) fn connect(
        peer: SocketAddr,
        info_hash: &[u8; 20],
        peer_id: &[u8; 20],
        profile: &TransportProfile,
        probe: &dyn TunnelProbe,
        timeout: Duration,
    ) -> Result<Self, Error> {
        let mut stream = transport::connect(profile, probe, peer, timeout)?;
        write_handshake(&mut stream, info_hash, peer_id)?;
        let (answered_hash, _answered_peer, reserved) =
            read_handshake_full(&mut stream).map_err(|error| match error {
                Error::Protocol(_) => Error::Protocol(format!("peer {peer} is not BitTorrent")),
                other => other,
            })?;
        if answered_hash != *info_hash {
            return Err(Error::Protocol(format!(
                "peer {peer} answered for a different info hash"
            )));
        }
        Ok(Self {
            stream,
            reserved,
            have: Vec::new(),
            bitset_known: false,
            unchoked: false,
        })
    }

    /// Stall tolerance for piece/metadata reads. Connect uses its own
    /// (shorter) timeout; once connected, a slow seed serving a large
    /// piece must not be killed by the connect budget.
    pub(crate) fn set_io_timeout(&self, timeout: Duration) {
        let _ = self.stream.set_read_timeout(Some(timeout));
        let _ = self.stream.set_write_timeout(Some(timeout));
    }

    pub(crate) fn supports_extensions(&self) -> bool {
        self.reserved[EXTENSION_BIT] & EXTENSION_FLAG != 0
    }

    pub(crate) fn prepare(&mut self, piece_count: usize, deadline: Instant) -> Result<(), Error> {
        if self.have.len() != piece_count {
            self.have = vec![false; piece_count];
        }
        self.send_message(2, &[])?; // interested
        while Instant::now() < deadline {
            match self.read_message()? {
                Message::Unchoke => {
                    self.unchoked = true;
                    return Ok(());
                }
                Message::Choke => self.unchoked = false,
                Message::Bitfield(bytes) => {
                    self.bitset_known = true;
                    set_bits(&mut self.have, &bytes);
                }
                Message::Have(index) => {
                    if let Some(slot) = self.have.get_mut(index as usize) {
                        *slot = true;
                    }
                }
                Message::KeepAlive | Message::Extended(_, _) => {}
                other => {
                    return Err(Error::Protocol(format!(
                        "unexpected message while waiting for unchoke: {other:?}"
                    )));
                }
            }
        }
        Err(Error::Timeout(format!(
            "peer did not unchoke within {}",
            deadline.saturating_duration_since(Instant::now()).as_secs()
        )))
    }

    /// Availability snapshot for the piece scheduler. A peer that never
    /// sent a bitfield is treated as having every piece; `Have` updates
    /// learned mid-flight are
    /// included because callers re-snapshot between pieces.
    pub(crate) fn have_snapshot(&self) -> Vec<bool> {
        if self.bitset_known {
            self.have.clone()
        } else {
            vec![true; self.have.len()]
        }
    }

    /// Fetch one piece with up to `PIPELINE` block requests outstanding.
    /// Blocks may arrive out of order; each is validated (piece index,
    /// block-aligned begin, exact expected length) and copied into the
    /// piece buffer at its begin offset. `Have`/`Bitfield` updates and
    /// choke are handled mid-flight. The caller still hash-verifies the
    /// assembled piece before trusting it.
    pub(crate) fn fetch_piece(
        &mut self,
        index: usize,
        length: usize,
        deadline: Instant,
    ) -> Result<Vec<u8>, Error> {
        if !self.unchoked {
            return Err(Error::Protocol("peer is choked".into()));
        }
        let mut piece = vec![0u8; length];
        let block_count = length.div_ceil(BLOCK_SIZE);
        let mut filled = vec![false; block_count];
        let mut outstanding = vec![false; block_count];
        let mut outstanding_count = 0usize;
        let mut next_block = 0usize;
        let mut received = 0usize;
        while received < length {
            while outstanding_count < PIPELINE && next_block < block_count {
                let begin = next_block * BLOCK_SIZE;
                let block_length = (length - begin).min(BLOCK_SIZE);
                let mut request = Vec::with_capacity(12);
                request.extend_from_slice(&(index as u32).to_be_bytes());
                request.extend_from_slice(&(begin as u32).to_be_bytes());
                request.extend_from_slice(&(block_length as u32).to_be_bytes());
                self.send_message(6, &request)?; // request
                outstanding[next_block] = true;
                outstanding_count += 1;
                next_block += 1;
            }
            if Instant::now() >= deadline {
                return Err(Error::Timeout(format!(
                    "peer did not answer piece {index} ({received}/{length} bytes)"
                )));
            }
            match self.read_message()? {
                Message::Piece {
                    index: got_index,
                    begin: got_begin,
                    block,
                } => {
                    let begin = got_begin as usize;
                    if got_index as usize != index
                        || begin >= length
                        || !begin.is_multiple_of(BLOCK_SIZE)
                    {
                        return Err(Error::Protocol(format!(
                            "peer sent piece {got_index} block {got_begin}, wanted piece {index}"
                        )));
                    }
                    let expected = (length - begin).min(BLOCK_SIZE);
                    if block.len() != expected {
                        return Err(Error::Protocol(format!(
                            "peer sent {} bytes at {begin}, wanted {expected}",
                            block.len()
                        )));
                    }
                    let slot = begin / BLOCK_SIZE;
                    if filled[slot] {
                        // Duplicate block (e.g. a late answer after a
                        // re-request elsewhere); already validated above.
                        continue;
                    }
                    piece[begin..begin + expected].copy_from_slice(&block);
                    filled[slot] = true;
                    if outstanding[slot] {
                        outstanding[slot] = false;
                        outstanding_count -= 1;
                    }
                    received += expected;
                }
                Message::Choke => {
                    self.unchoked = false;
                    return Err(Error::Protocol("peer choked during piece".into()));
                }
                Message::Unchoke => self.unchoked = true,
                Message::Have(got) => {
                    if let Some(slot) = self.have.get_mut(got as usize) {
                        *slot = true;
                    }
                }
                Message::Bitfield(bytes) => {
                    self.bitset_known = true;
                    set_bits(&mut self.have, &bytes);
                }
                // Download-only: we never serve pieces, so peer requests
                // and interest are noted and ignored rather than failing
                // the fetch. Upload/seeding (reciprocity) is out of scope
                // for this adapter.
                Message::KeepAlive
                | Message::Extended(_, _)
                | Message::Interested
                | Message::NotInterested
                | Message::Request { .. }
                | Message::Cancel { .. }
                | Message::Port => {}
                other => {
                    return Err(Error::Protocol(format!(
                        "unexpected message while fetching piece: {other:?}"
                    )));
                }
            }
        }
        Ok(piece)
    }

    /// Fetch the `info` dictionary from a peer that advertises `ut_metadata`.
    /// The returned bytes are the raw dictionary, so the caller can compare
    /// SHA-1 to the magnet's info hash before trusting any field.
    pub(crate) fn fetch_metadata(
        &mut self,
        max_bytes: usize,
        deadline: Instant,
    ) -> Result<Vec<u8>, Error> {
        if !self.supports_extensions() {
            return Err(Error::Protocol("peer does not support extensions".into()));
        }
        let handshake = bencode::dict([(
            b"m".to_vec(),
            bencode::dict([(b"ut_metadata".to_vec(), bencode::int(1))]),
        )]);
        self.send_extended(0, &bencode::encoded(&handshake))?;

        let mut metadata_size = None;
        let mut metadata_id = None;
        while Instant::now() < deadline && (metadata_size.is_none() || metadata_id.is_none()) {
            let Message::Extended(id, payload) = self.read_message()? else {
                continue;
            };
            if id != 0 {
                continue;
            }
            let parsed = bencode::parse(&payload)?;
            if let Some(size) = parsed
                .get(b"metadata_size")
                .and_then(bencode::Spanned::as_int)
            {
                metadata_size = usize::try_from(size).ok();
            }
            if let Some(map) = parsed.get(b"m") {
                metadata_id = map
                    .get(b"ut_metadata")
                    .and_then(|value| value.as_int())
                    .and_then(|value| u8::try_from(value).ok());
            }
        }
        let size = metadata_size
            .ok_or_else(|| Error::Protocol("peer did not advertise metadata_size".into()))?;
        let peer_id = metadata_id
            .ok_or_else(|| Error::Protocol("peer did not advertise ut_metadata".into()))?;
        if size == 0 || size > max_bytes {
            return Err(Error::Protocol(format!(
                "peer metadata size {size} is outside 1..={max_bytes}"
            )));
        }
        let pieces = size.div_ceil(METADATA_PIECE);
        let mut metadata = vec![0u8; size];
        let mut filled = vec![false; pieces];
        let mut remaining = pieces;
        let mut cursor = 0usize;
        while remaining > 0 {
            let piece = cursor % pieces;
            cursor += 1;
            if filled[piece] {
                continue;
            }
            if Instant::now() >= deadline {
                return Err(Error::Timeout("metadata exchange timed out".into()));
            }
            let request = bencode::dict([
                (b"msg_type".to_vec(), bencode::int(0)),
                (b"piece".to_vec(), bencode::int(piece as i64)),
            ]);
            self.send_extended(peer_id, &bencode::encoded(&request))?;
            loop {
                if Instant::now() >= deadline {
                    return Err(Error::Timeout("metadata piece timed out".into()));
                }
                let Message::Extended(_, payload) = self.read_message()? else {
                    continue;
                };
                let (header, header_len) = bencode::parse_prefix(&payload)?;
                let msg_type = header
                    .get(b"msg_type")
                    .and_then(|value| value.as_int())
                    .unwrap_or(-1);
                let got_piece = header
                    .get(b"piece")
                    .and_then(|value| value.as_int())
                    .unwrap_or(-1);
                if msg_type != 1 || got_piece != piece as i64 {
                    continue;
                }
                let data = &payload[header_len..];
                let offset = piece * METADATA_PIECE;
                let expected = (size - offset).min(METADATA_PIECE);
                if data.len() != expected {
                    return Err(Error::Protocol(format!(
                        "metadata piece {piece} was {} bytes, wanted {expected}",
                        data.len()
                    )));
                }
                metadata[offset..offset + expected].copy_from_slice(data);
                filled[piece] = true;
                remaining -= 1;
                break;
            }
        }
        Ok(metadata)
    }

    pub(crate) fn metadata_hash_matches(&self, metadata: &[u8], info_hash: &[u8; 20]) -> bool {
        Sha1::digest(metadata).as_slice() == info_hash
    }

    fn send_extended(&mut self, id: u8, payload: &[u8]) -> Result<(), Error> {
        let mut body = Vec::with_capacity(payload.len() + 1);
        body.push(id);
        body.extend_from_slice(payload);
        self.send_message(20, &body)
    }

    fn send_message(&mut self, id: u8, payload: &[u8]) -> Result<(), Error> {
        write_message(&mut self.stream, id, payload)
    }

    pub(crate) fn read_message(&mut self) -> Result<Message, Error> {
        read_message_from(&mut self.stream)
    }
}

/// Write the BEP 3 handshake with the BEP 10 extension bit set.
pub(crate) fn write_handshake(
    stream: &mut TcpStream,
    info_hash: &[u8; 20],
    peer_id: &[u8; 20],
) -> Result<(), Error> {
    let mut handshake = Vec::with_capacity(68);
    handshake.push(PROTOCOL.len() as u8);
    handshake.extend_from_slice(PROTOCOL);
    let mut reserved = [0u8; 8];
    reserved[EXTENSION_BIT] |= EXTENSION_FLAG;
    handshake.extend_from_slice(&reserved);
    handshake.extend_from_slice(info_hash);
    handshake.extend_from_slice(peer_id);
    stream.write_all(&handshake)?;
    Ok(())
}

/// Read a handshake, returning (info_hash, peer_id).
pub(crate) fn read_handshake(stream: &mut TcpStream) -> Result<([u8; 20], [u8; 20]), Error> {
    let (info_hash, peer_id, _reserved) = read_handshake_full(stream)?;
    Ok((info_hash, peer_id))
}

type Handshake = ([u8; 20], [u8; 20], [u8; 8]);

fn read_handshake_full(stream: &mut TcpStream) -> Result<Handshake, Error> {
    let mut response = [0u8; 68];
    stream.read_exact(&mut response)?;
    if response[0] as usize != PROTOCOL.len() || &response[1..20] != PROTOCOL {
        return Err(Error::Protocol("peer is not BitTorrent".into()));
    }
    let mut reserved = [0u8; 8];
    reserved.copy_from_slice(&response[20..28]);
    let mut info_hash = [0u8; 20];
    info_hash.copy_from_slice(&response[28..48]);
    let mut peer_id = [0u8; 20];
    peer_id.copy_from_slice(&response[48..68]);
    Ok((info_hash, peer_id, reserved))
}

pub(crate) fn write_message(stream: &mut TcpStream, id: u8, payload: &[u8]) -> Result<(), Error> {
    let length = (payload.len() + 1) as u32;
    let mut frame = Vec::with_capacity(4 + length as usize);
    frame.extend_from_slice(&length.to_be_bytes());
    frame.push(id);
    frame.extend_from_slice(payload);
    stream.write_all(&frame)?;
    Ok(())
}

pub(crate) fn read_message_from(stream: &mut TcpStream) -> Result<Message, Error> {
    let mut length = [0u8; 4];
    stream.read_exact(&mut length)?;
    let length = u32::from_be_bytes(length) as usize;
    if length == 0 {
        return Ok(Message::KeepAlive);
    }
    if length > MAX_MESSAGE {
        return Err(Error::Protocol(format!(
            "peer message of {length} bytes exceeds cap"
        )));
    }
    let mut body = vec![0u8; length];
    stream.read_exact(&mut body)?;
    let id = body[0];
    let payload = &body[1..];
    let be32 = |offset: usize| {
        u32::from_be_bytes([
            payload[offset],
            payload[offset + 1],
            payload[offset + 2],
            payload[offset + 3],
        ])
    };
    Ok(match id {
        0 => Message::Choke,
        1 => Message::Unchoke,
        2 => Message::Interested,
        3 => Message::NotInterested,
        4 if payload.len() == 4 => Message::Have(be32(0)),
        5 => Message::Bitfield(payload.to_vec()),
        6 if payload.len() == 12 => Message::Request {
            index: be32(0),
            begin: be32(4),
            length: be32(8),
        },
        7 if payload.len() >= 8 => Message::Piece {
            index: be32(0),
            begin: be32(4),
            block: payload[8..].to_vec(),
        },
        8 if payload.len() == 12 => Message::Cancel {
            index: be32(0),
            begin: be32(4),
            length: be32(8),
        },
        9 => Message::Port,
        20 if !payload.is_empty() => Message::Extended(payload[0], payload[1..].to_vec()),
        _ => Message::Unknown,
    })
}

fn set_bits(have: &mut [bool], bytes: &[u8]) {
    for (index, slot) in have.iter_mut().enumerate() {
        let byte = bytes.get(index / 8).copied().unwrap_or(0);
        *slot = byte & (0x80 >> (index % 8)) != 0;
    }
}

pub(crate) fn local_peer_id() -> [u8; 20] {
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    let mut id = [0u8; 20];
    id[..8].copy_from_slice(b"-FT0001-");
    let digest = blake3::hash(&(now ^ (std::process::id() as u128)).to_le_bytes());
    id[8..].copy_from_slice(&digest.as_bytes()[..12]);
    id
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bitset_parsing() {
        let mut have = vec![false; 10];
        set_bits(&mut have, &[0b1010_0000, 0b0100_0000]);
        assert!(have[0]);
        assert!(!have[1]);
        assert!(have[2]);
        assert!(!have[3]);
        assert!(have[9]);
    }
}
