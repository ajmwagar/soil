//! A low-level writer for ManimGX take streams.
//!
//! A take is the engine's own frame recording: uploads (paths, point clouds, rows,
//! textures) keyed by content, then frames (a view, one 336-byte record per object),
//! notes, sound and an end. This crate writes that stream without Python and without
//! a renderer. It is deliberately below scenes and animations: a caller supplies the
//! arrays, view bytes and record bytes.
//!
//! Arrays are written with zstd raw blocks. Raw blocks are valid zstd and are enough
//! for a low-level codec; a later revision can add compression without changing the
//! message format.

use std::collections::BTreeSet;

pub const TAKE_VERSION: u32 = 1;
pub const RECORD_BYTES: usize = 336;
pub const VIEW_FLOATS: usize = 188;
pub const START: u8 = 14;
pub const PATH: u8 = 1;
pub const POINTS: u8 = 2;
pub const MESH: u8 = 3;
pub const ROWS: u8 = 4;
pub const TEXTURE: u8 = 5;
pub const GROW: u8 = 6;
pub const FRAME: u8 = 8;
pub const NOTE: u8 = 9;
pub const SOUND: u8 = 10;
pub const ARRAY: u8 = 11;
pub const END: u8 = 12;
pub const ENVIRONMENT: u8 = 13;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum ArrayKind {
    MeshPoints = 0,
    MeshUvs = 1,
    MeshNormals = 2,
    MeshTriangles = 3,
    PathPoints = 4,
    PathSubpaths = 5,
    Points = 6,
    Rows = 7,
    Texture = 8,
    Records = 9,
}

impl ArrayKind {
    fn width(self) -> usize {
        match self {
            ArrayKind::PathPoints => 8,
            ArrayKind::Texture => 1,
            _ => 4,
        }
    }
    fn lanes(self) -> usize {
        match self {
            ArrayKind::MeshPoints | ArrayKind::MeshNormals | ArrayKind::PathPoints => 3,
            ArrayKind::MeshUvs => 2,
            ArrayKind::MeshTriangles => 1,
            ArrayKind::Records => RECORD_BYTES / 4,
            _ => 4,
        }
    }
    fn float(self) -> bool {
        matches!(
            self,
            ArrayKind::MeshPoints
                | ArrayKind::MeshUvs
                | ArrayKind::MeshNormals
                | ArrayKind::PathPoints
                | ArrayKind::Points
                | ArrayKind::Rows
        )
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TakeError(pub String);

impl std::fmt::Display for TakeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for TakeError {}

#[derive(Default)]
pub struct TakeWriter {
    buffer: Vec<u8>,
    sent: BTreeSet<u64>,
}

impl TakeWriter {
    pub fn new() -> Self {
        Self::default()
    }

    fn begin(&mut self, op: u8) -> usize {
        let at = self.buffer.len();
        self.buffer.extend_from_slice(&[0; 4]);
        self.buffer.push(op);
        at
    }

    fn finish_message(&mut self, at: usize) {
        let n = (self.buffer.len() - at - 4) as u32;
        self.buffer[at..at + 4].copy_from_slice(&n.to_le_bytes());
    }

    fn put(&mut self, bytes: &[u8]) {
        self.buffer.extend_from_slice(bytes);
    }
    fn string(&mut self, bytes: &[u8]) {
        self.put(&(bytes.len() as u32).to_le_bytes());
        self.put(bytes);
    }
    fn key(&mut self, key: u64) {
        self.put(&key.to_le_bytes());
    }

    pub fn start(&mut self, width: u32, height: u32, fps: f64) -> Result<(), TakeError> {
        if width == 0 || height == 0 || !fps.is_finite() || fps <= 0.0 {
            return Err(TakeError(
                "take needs positive dimensions and a finite positive fps".into(),
            ));
        }
        let at = self.begin(START);
        self.put(&TAKE_VERSION.to_le_bytes());
        self.put(&width.to_le_bytes());
        self.put(&height.to_le_bytes());
        self.put(&fps.to_le_bytes());
        self.finish_message(at);
        Ok(())
    }

    /// Write one array under `key`. Equal keys are sent once, as ManimGX's writer does.
    pub fn array(&mut self, kind: ArrayKind, key: u64, data: &[u8]) -> Result<u64, TakeError> {
        if key == 0 {
            return Err(TakeError("array key 0 is reserved".into()));
        }
        if self.sent.contains(&key) {
            return Ok(key);
        }
        let compressed = zstd_raw(&planes(kind, &ordered(kind, data)));
        let at = self.begin(ARRAY);
        self.key(key);
        self.key(0); // ALONE: no base
        self.put(&[kind as u8, 0]);
        self.string(&compressed);
        self.finish_message(at);
        self.sent.insert(key);
        Ok(key)
    }

    pub fn path(
        &mut self,
        key: u64,
        centroid_area: [f32; 6],
        points: &[u8],
        subpaths: &[u8],
    ) -> Result<(), TakeError> {
        if key == 0 {
            return Err(TakeError("path key 0 is reserved".into()));
        }
        let points_key = self.array(ArrayKind::PathPoints, key ^ 0x9e37_79b9_7f4a_7c15, points)?;
        let subpaths_key = self.array(
            ArrayKind::PathSubpaths,
            key ^ 0x85eb_ca6b_38d0_13a9,
            subpaths,
        )?;
        let at = self.begin(PATH);
        self.key(key);
        for value in centroid_area {
            self.put(&value.to_le_bytes());
        }
        self.key(points_key);
        self.key(subpaths_key);
        self.finish_message(at);
        Ok(())
    }

    pub fn points(&mut self, key: u64, vertices: &[u8]) -> Result<(), TakeError> {
        if key == 0 {
            return Err(TakeError("points key 0 is reserved".into()));
        }
        let key = self.array(ArrayKind::Points, key, vertices)?;
        let at = self.begin(POINTS);
        self.key(key);
        self.finish_message(at);
        Ok(())
    }

    pub fn rows(&mut self, key: u64, rows: &[u8]) -> Result<(), TakeError> {
        if key == 0 {
            return Err(TakeError("rows key 0 is reserved".into()));
        }
        let key = self.array(ArrayKind::Rows, key, rows)?;
        let at = self.begin(ROWS);
        self.key(key);
        self.finish_message(at);
        Ok(())
    }

    pub fn texture(
        &mut self,
        key: u64,
        width: u32,
        height: u32,
        rgba: &[u8],
    ) -> Result<(), TakeError> {
        if key == 0 {
            return Err(TakeError("texture key 0 is reserved".into()));
        }
        if rgba.len() != width as usize * height as usize * 4 {
            return Err(TakeError("texture bytes must be width*height*4".into()));
        }
        let array = self.array(ArrayKind::Texture, key ^ 0x94d0_49bb_1331_11eb, rgba)?;
        let at = self.begin(TEXTURE);
        self.key(key);
        self.put(&width.to_le_bytes());
        self.put(&height.to_le_bytes());
        self.key(array);
        self.finish_message(at);
        Ok(())
    }

    pub fn mesh(
        &mut self,
        key: u64,
        outline: u32,
        block: u32,
        points: &[u8],
        uvs: &[u8],
        normals: &[u8],
        triangles: &[u8],
    ) -> Result<(), TakeError> {
        if key == 0 {
            return Err(TakeError("mesh key 0 is reserved".into()));
        }
        let points = self.array(ArrayKind::MeshPoints, key ^ 0xa076_1d64_78bd_642f, points)?;
        let uvs = self.array(ArrayKind::MeshUvs, key ^ 0xe703_7ed1_a0b4_28db, uvs)?;
        let normals = self.array(ArrayKind::MeshNormals, key ^ 0x8ebc_6af0_9c88_c6e3, normals)?;
        let triangles = self.array(
            ArrayKind::MeshTriangles,
            key ^ 0x5899_65cc_7537_4cc3,
            triangles,
        )?;
        let at = self.begin(MESH);
        self.key(key);
        self.put(&outline.to_le_bytes());
        self.put(&block.to_le_bytes());
        for n in [points, uvs, normals, triangles] {
            self.key(n);
        }
        self.finish_message(at);
        Ok(())
    }

    pub fn grow(&mut self, key: u64, closed: bool, tail: &[u8]) -> Result<(), TakeError> {
        if key == 0 {
            return Err(TakeError("grow key 0 is reserved".into()));
        }
        let tail = self.array(ArrayKind::PathPoints, key ^ 0x9e37_79b9_7f4a_7c16, tail)?;
        let at = self.begin(GROW);
        self.key(key);
        self.put(&[closed as u8]);
        self.key(tail);
        self.finish_message(at);
        Ok(())
    }

    pub fn environment(
        &mut self,
        id: u32,
        width: u32,
        height: u32,
        rgbe: &[u8],
    ) -> Result<(), TakeError> {
        if width == 0 || height == 0 || rgbe.len() != width as usize * height as usize * 4 {
            return Err(TakeError("environment bytes must be width*height*4".into()));
        }
        let array = self.array(ArrayKind::Texture, id as u64 ^ 0x94d0_49bb_1331_11ec, rgbe)?;
        let at = self.begin(ENVIRONMENT);
        self.put(&id.to_le_bytes());
        self.put(&width.to_le_bytes());
        self.put(&height.to_le_bytes());
        self.key(array);
        self.finish_message(at);
        Ok(())
    }

    pub fn note(&mut self, json: &str) {
        let at = self.begin(NOTE);
        self.string(json.as_bytes());
        self.finish_message(at);
    }

    pub fn sound(&mut self, file: &[u8]) {
        let at = self.begin(SOUND);
        self.string(file);
        self.finish_message(at);
    }

    /// One frame. `records` is one 336-byte record per object.
    pub fn frame(
        &mut self,
        view: &[u8],
        records: &[u8],
        repeat: u32,
        cameras: &[Camera],
    ) -> Result<(), TakeError> {
        if view.len() != VIEW_FLOATS * 4 {
            return Err(TakeError(format!(
                "view must be {} bytes ({} f32)",
                VIEW_FLOATS * 4,
                VIEW_FLOATS
            )));
        }
        if !records.len().is_multiple_of(RECORD_BYTES) {
            return Err(TakeError(format!(
                "records must be a multiple of {RECORD_BYTES} bytes"
            )));
        }
        let records_key = self.array(ArrayKind::Records, self.next_key(0x1000_0000), records)?;
        let mut camera_rows = Vec::with_capacity(cameras.len());
        for (index, camera) in cameras.iter().enumerate() {
            if camera.view.len() != VIEW_FLOATS * 4 {
                return Err(TakeError(format!(
                    "camera {index} view must be {} bytes",
                    VIEW_FLOATS * 4
                )));
            }
            if !camera.records.len().is_multiple_of(RECORD_BYTES) {
                return Err(TakeError(format!(
                    "camera {index} records must be a multiple of {RECORD_BYTES}"
                )));
            }
            let key = self.array(
                ArrayKind::Records,
                self.next_key(0x2000_0000 + index as u64),
                &camera.records,
            )?;
            camera_rows.push((
                camera.key,
                camera.width,
                camera.height,
                camera.view.clone(),
                key,
            ));
        }
        let at = self.begin(FRAME);
        self.put(&repeat.to_le_bytes());
        self.string(view);
        self.key(records_key);
        self.put(&(camera_rows.len() as u32).to_le_bytes());
        for (key, width, height, view, records) in camera_rows {
            self.key(key);
            self.put(&width.to_le_bytes());
            self.put(&height.to_le_bytes());
            self.string(&view);
            self.key(records);
        }
        self.finish_message(at);
        Ok(())
    }

    fn next_key(&self, base: u64) -> u64 {
        // Frame record arrays must not collide with caller uploads. The caller owns the
        // low half; this starts high and steps.
        let mut key = base;
        while self.sent.contains(&key) {
            key = key.wrapping_add(1);
        }
        key
    }

    pub fn end(&mut self, failed: bool) {
        let at = self.begin(END);
        self.put(&[failed as u8]);
        self.finish_message(at);
    }

    pub fn into_bytes(self) -> Vec<u8> {
        self.buffer
    }
}

#[derive(Clone, Debug)]
pub struct Camera {
    pub key: u64,
    pub width: u32,
    pub height: u32,
    pub view: Vec<u8>,
    pub records: Vec<u8>,
}

/// A 2D camera view, matching ManimGX's view uniform layout.
pub fn view_2d(
    width: u32,
    height: u32,
    frame_width: f32,
    frame_height: f32,
    background: [f32; 4],
) -> Vec<u8> {
    let hw = frame_width / 2.0;
    let hh = frame_height / 2.0;
    let projection = [
        [1.0 / hw, 0.0, 0.0, 0.0],
        [0.0, 1.0 / hh, 0.0, 0.0],
        [0.0, 0.0, 0.0, 0.5],
        [0.0, 0.0, 0.0, 1.0],
    ];
    let overlay = [
        [1.0 / hw, 0.0, 0.0, 0.0],
        [0.0, 1.0 / hh, 0.0, 0.0],
        [0.0, 0.0, 0.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ];
    let transpose = |m: [[f32; 4]; 4]| -> Vec<f32> {
        let mut out = Vec::with_capacity(16);
        for c in 0..4 {
            for r in 0..4 {
                out.push(m[r][c]);
            }
        }
        out
    };
    let mut out = Vec::with_capacity(VIEW_FLOATS);
    out.extend(transpose(projection));
    out.extend(transpose(overlay));
    out.extend([
        width as f32,
        height as f32,
        height as f32 / frame_height,
        1.0,
    ]);
    out.extend([0.0, 0.0, 0.0, 0.0]); // light source
    out.extend([0.0, 0.0, 1.0, 0.0]); // toward, bias
    out.extend(background);
    out.extend([0.0; 4]); // eye
    out.extend([0.0, 1.0, 1.0, 0.0]); // no lights, exposure, tone, bloom
    out.extend([0.0; 16 * 8]);
    out.extend([0.0; 4]); // ambient occlusion
    debug_assert_eq!(out.len(), VIEW_FLOATS);
    out.into_iter().flat_map(f32::to_le_bytes).collect()
}

/// One object record. This is the low-level record the engine reads, not a scene object.
#[derive(Clone, Debug)]
pub struct Record {
    pub key1: u64,
    pub key2: u64,
    pub fill_rows: u64,
    pub stroke_rows: u64,
    pub fill_rows2: u64,
    pub stroke_rows2: u64,
    pub texture: u64,
    pub flags: u64,
    pub m1: [[f32; 4]; 3],
    pub m2: [[f32; 4]; 3],
    pub fill: [f32; 4],
    pub stroke: [f32; 4],
    pub background: [f32; 4],
    pub fill2: [f32; 4],
    pub stroke2: [f32; 4],
    pub background2: [f32; 4],
    pub params: [f32; 4],
    pub gradient_a: [f32; 4],
    pub gradient_b: [f32; 4],
    pub dash: [f32; 4],
    pub material: [f32; 4],
}

impl Default for Record {
    fn default() -> Self {
        Self {
            key1: 0,
            key2: 0,
            fill_rows: 0,
            stroke_rows: 0,
            fill_rows2: 0,
            stroke_rows2: 0,
            texture: 0,
            flags: 0,
            m1: [
                [1.0, 0.0, 0.0, 0.0],
                [0.0, 1.0, 0.0, 0.0],
                [0.0, 0.0, 0.0, 0.0],
            ],
            m2: [[0.0; 4]; 3],
            fill: [0.0; 4],
            stroke: [0.0; 4],
            background: [0.0; 4],
            fill2: [0.0; 4],
            stroke2: [0.0; 4],
            background2: [0.0; 4],
            params: [0.0; 4],
            gradient_a: [0.0; 4],
            gradient_b: [0.0; 4],
            dash: [0.0; 4],
            material: [0.0, 0.5, 0.5, 0.0],
        }
    }
}

impl Record {
    /// A filled path with `curves` cubic curves, placed by identity.
    pub fn filled_path(key: u64, curves: u32, fill: [f32; 4]) -> Self {
        let record = Self {
            key1: key,
            fill,
            fill2: fill,
            params: [0.0, curves as f32, 0.0, 0.0],
            ..Self::default()
        };
        record
    }

    pub fn to_bytes(&self) -> [u8; RECORD_BYTES] {
        let mut out = Vec::with_capacity(RECORD_BYTES);
        for n in [
            self.key1,
            self.key2,
            self.fill_rows,
            self.stroke_rows,
            self.fill_rows2,
            self.stroke_rows2,
            self.texture,
            self.flags,
        ] {
            out.extend(n.to_le_bytes());
        }
        for row in self.m1 {
            for value in row {
                out.extend(value.to_le_bytes());
            }
        }
        for row in self.m2 {
            for value in row {
                out.extend(value.to_le_bytes());
            }
        }
        for values in [
            self.fill,
            self.stroke,
            self.background,
            self.fill2,
            self.stroke2,
            self.background2,
            self.params,
            self.gradient_a,
            self.gradient_b,
            self.dash,
            self.material,
        ] {
            for value in values {
                out.extend(value.to_le_bytes());
            }
        }
        out.try_into().expect("record is exactly 336 bytes")
    }
}

/// A polygon as cubic curves: one cubic per edge, control points at thirds.
pub fn polygon_path(points: &[(f64, f64)]) -> (Vec<u8>, Vec<u8>, [f32; 6]) {
    let mut control = Vec::with_capacity(points.len() * 4 * 3);
    for i in 0..points.len() {
        let (x0, y0) = points[i];
        let (x1, y1) = points[(i + 1) % points.len()];
        let (dx, dy) = (x1 - x0, y1 - y0);
        for (x, y) in [
            (x0, y0),
            (x0 + dx / 3.0, y0 + dy / 3.0),
            (x0 + 2.0 * dx / 3.0, y0 + 2.0 * dy / 3.0),
            (x1, y1),
        ] {
            control.extend(x.to_le_bytes());
            control.extend(y.to_le_bytes());
            control.extend(0.0f64.to_le_bytes());
        }
    }
    let mut subpaths = Vec::with_capacity(16);
    for n in [0u32, points.len() as u32, 1, 0] {
        subpaths.extend(n.to_le_bytes());
    }
    // Mean of the control points and the Newell area vector, as the engine's feeder sends it.
    let mut mean = [0.0f64; 3];
    for chunk in control.chunks_exact(24) {
        mean[0] += f64::from_le_bytes(chunk[0..8].try_into().unwrap());
        mean[1] += f64::from_le_bytes(chunk[8..16].try_into().unwrap());
    }
    let count = (control.len() / 24) as f64;
    mean[0] /= count;
    mean[1] /= count;
    let mut area = [0.0f64; 3];
    for i in 0..points.len() {
        let (x0, y0) = points[i];
        let (x1, y1) = points[(i + 1) % points.len()];
        area[0] += (y0 - y1) * 0.0;
        area[1] += (x1 - x0) * 0.0;
        area[2] += (x1 - x0) * (y1 + y0);
    }
    (
        control,
        subpaths,
        [
            mean[0] as f32,
            mean[1] as f32,
            0.0,
            area[0] as f32,
            area[1] as f32,
            -area[2] as f32,
        ],
    )
}

/// Floats as integers that order as they do, as the engine's `pack` does before
/// transposing. Non-float arrays pass through.
fn ordered(kind: ArrayKind, data: &[u8]) -> Vec<u8> {
    if !kind.float() {
        return data.to_vec();
    }
    let width = kind.width();
    let mut out = data.to_vec();
    for value in out.chunks_exact_mut(width) {
        if width == 8 {
            let bits = u64::from_le_bytes(value.try_into().unwrap());
            let transformed = if bits & (1 << 63) != 0 {
                !bits
            } else {
                bits | (1 << 63)
            };
            value.copy_from_slice(&transformed.to_le_bytes());
        } else {
            let bits = u32::from_le_bytes(value.try_into().unwrap());
            let transformed = if bits & (1 << 31) != 0 {
                !bits
            } else {
                bits | (1 << 31)
            };
            value.copy_from_slice(&transformed.to_le_bytes());
        }
    }
    out
}

/// The engine's array coding: elements lane by lane, then byte by byte, before zstd.
/// `data` is the canonical little-endian array (f64, f32, u32 or u8 elements).
fn planes(kind: ArrayKind, data: &[u8]) -> Vec<u8> {
    let width = kind.width();
    if width == 0 || !data.len().is_multiple_of(width) {
        return data.to_vec();
    }
    let n = data.len() / width;
    let lanes = if kind.lanes() > 1 && n.is_multiple_of(kind.lanes()) {
        kind.lanes()
    } else {
        1
    };
    let per = n / lanes.max(1);
    let mut out = vec![0u8; data.len()];
    for i in 0..n {
        let at = (i % lanes) * per + i / lanes;
        for b in 0..width {
            out[b * n + at] = data[i * width + b];
        }
    }
    out
}

/// A minimal zstd frame with raw blocks. Valid zstd; compression can come later.
pub fn zstd_raw(data: &[u8]) -> Vec<u8> {
    const MAX: usize = 128 * 1024;
    let mut out = vec![0x28, 0xb5, 0x2f, 0xfd];
    let n = data.len();
    let (flag, fcs): (u8, Vec<u8>) = if n < 256 {
        (0, vec![n as u8])
    } else if n < 256 + 65536 {
        (1, ((n - 256) as u16).to_le_bytes().to_vec())
    } else if n <= u32::MAX as usize {
        (2, (n as u32).to_le_bytes().to_vec())
    } else {
        (3, (n as u64).to_le_bytes().to_vec())
    };
    out.push(0x20 | (flag << 6));
    out.extend(fcs);
    if data.is_empty() {
        out.extend([1, 0, 0]); // last raw block, size 0
        return out;
    }
    let mut at = 0;
    while at < n {
        let len = (n - at).min(MAX);
        let last = if at + len == n { 1u32 } else { 0 };
        let header = last | (len as u32) << 3;
        out.extend(&header.to_le_bytes()[..3]);
        out.extend(&data[at..at + len]);
        at += len;
    }
    out
}

/// Parse a take's message framing. It does not decode arrays; it proves the stream is
/// complete and gives the caller exact offsets.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Message {
    pub op: u8,
    pub offset: usize,
    pub length: usize,
}

pub fn messages(data: &[u8]) -> Result<Vec<Message>, TakeError> {
    let mut out = Vec::new();
    let mut at = 0;
    while at < data.len() {
        if data.len() - at < 5 {
            return Err(TakeError("take ends inside a message header".into()));
        }
        let n = u32::from_le_bytes(data[at..at + 4].try_into().unwrap()) as usize;
        if n < 1 || data.len() - at - 4 < n {
            return Err(TakeError("take message length is invalid".into()));
        }
        out.push(Message {
            op: data[at + 4],
            offset: at,
            length: n,
        });
        at += 4 + n;
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_take_has_start_and_end() {
        let mut w = TakeWriter::new();
        w.start(320, 180, 30.0).unwrap();
        w.end(false);
        let take = w.into_bytes();
        let msgs = messages(&take).unwrap();
        assert_eq!(
            msgs.iter().map(|m| m.op).collect::<Vec<_>>(),
            vec![START, END]
        );
    }

    #[test]
    fn record_is_336_bytes() {
        let record = Record::filled_path(7, 4, [0.0, 0.5, 1.0, 1.0]);
        assert_eq!(record.to_bytes().len(), 336);
    }

    #[test]
    fn zstd_raw_round_trips() {
        use std::io::Read;
        for data in [b"".as_slice(), b"hello".as_slice(), &[7u8; 300_000]] {
            let frame = zstd_raw(data);
            assert_eq!(&frame[..4], &[0x28, 0xb5, 0x2f, 0xfd]);
            let mut decoded = Vec::new();
            ruzstd::decoding::StreamingDecoder::new(&frame[..])
                .unwrap()
                .read_to_end(&mut decoded)
                .unwrap();
            assert_eq!(decoded, data);
        }
    }
}
