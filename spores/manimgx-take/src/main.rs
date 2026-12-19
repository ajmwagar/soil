//! `manimgx-take`: a low-level take encoder and frame inspector.
//!
//! No Python, no ManimGX scene interpreter, no renderer. It writes and reads the
//! engine's own take stream. `encode` takes a JSON spec of arrays/frames; `demo`
//! writes one filled rectangle for a smoke test; `inspect` checks framing.

use std::fs;
use std::io::{self, Write};

use base64::Engine;
use base64::engine::general_purpose::STANDARD as BASE64;
use serde::Deserialize;

use manimgx_take::{ArrayKind, Camera, Record, TakeWriter, messages, polygon_path, view_2d};

#[derive(Debug, Deserialize)]
struct Spec {
    width: u32,
    height: u32,
    fps: f64,
    #[serde(default)]
    uploads: Vec<Upload>,
    #[serde(default)]
    frames: Vec<Frame>,
    #[serde(default)]
    notes: Vec<String>,
    #[serde(default)]
    sound: Option<String>,
    #[serde(default)]
    failed: bool,
}

#[derive(Debug, Deserialize)]
#[serde(tag = "kind", rename_all = "kebab-case")]
enum Upload {
    Path {
        key: u64,
        centroid_area: [f32; 6],
        points: String,
        subpaths: String,
    },
    Points {
        key: u64,
        vertices: String,
    },
    Rows {
        key: u64,
        rows: String,
    },
    Texture {
        key: u64,
        width: u32,
        height: u32,
        rgba: String,
    },
    Array {
        key: u64,
        array_kind: String,
        data: String,
    },
    Mesh {
        key: u64,
        outline: u32,
        block: u32,
        points: String,
        uvs: String,
        normals: String,
        triangles: String,
    },
    Grow {
        key: u64,
        closed: bool,
        tail: String,
    },
    Environment {
        id: u32,
        width: u32,
        height: u32,
        rgbe: String,
    },
}

#[derive(Debug, Deserialize)]
struct Frame {
    view: String,
    records: String,
    #[serde(default = "one")]
    repeat: u32,
    #[serde(default)]
    cameras: Vec<CameraSpec>,
}

#[derive(Debug, Deserialize)]
struct CameraSpec {
    key: u64,
    width: u32,
    height: u32,
    view: String,
    records: String,
}

fn one() -> u32 {
    1
}
fn decode(value: &str) -> Result<Vec<u8>, String> {
    BASE64.decode(value).map_err(|e| format!("base64: {e}"))
}

fn encode_spec(spec: &Spec) -> Result<Vec<u8>, String> {
    let mut writer = TakeWriter::new();
    writer
        .start(spec.width, spec.height, spec.fps)
        .map_err(|e| e.to_string())?;
    for upload in &spec.uploads {
        match upload {
            Upload::Path {
                key,
                centroid_area,
                points,
                subpaths,
            } => {
                writer
                    .path(*key, *centroid_area, &decode(points)?, &decode(subpaths)?)
                    .map_err(|e| e.to_string())?;
            }
            Upload::Points { key, vertices } => {
                writer
                    .points(*key, &decode(vertices)?)
                    .map_err(|e| e.to_string())?;
            }
            Upload::Rows { key, rows } => {
                writer
                    .rows(*key, &decode(rows)?)
                    .map_err(|e| e.to_string())?;
            }
            Upload::Texture {
                key,
                width,
                height,
                rgba,
            } => {
                writer
                    .texture(*key, *width, *height, &decode(rgba)?)
                    .map_err(|e| e.to_string())?;
            }
            Upload::Array {
                key,
                array_kind,
                data,
            } => {
                let kind = match array_kind.as_str() {
                    "mesh-points" => ArrayKind::MeshPoints,
                    "mesh-uvs" => ArrayKind::MeshUvs,
                    "mesh-normals" => ArrayKind::MeshNormals,
                    "mesh-triangles" => ArrayKind::MeshTriangles,
                    "path-points" => ArrayKind::PathPoints,
                    "path-subpaths" => ArrayKind::PathSubpaths,
                    "points" => ArrayKind::Points,
                    "rows" => ArrayKind::Rows,
                    "texture" => ArrayKind::Texture,
                    "records" => ArrayKind::Records,
                    other => return Err(format!("unknown array kind {other}")),
                };
                writer
                    .array(kind, *key, &decode(data)?)
                    .map_err(|e| e.to_string())?;
            }
            Upload::Mesh {
                key,
                outline,
                block,
                points,
                uvs,
                normals,
                triangles,
            } => {
                writer
                    .mesh(
                        *key,
                        *outline,
                        *block,
                        &decode(points)?,
                        &decode(uvs)?,
                        &decode(normals)?,
                        &decode(triangles)?,
                    )
                    .map_err(|e| e.to_string())?;
            }
            Upload::Grow { key, closed, tail } => {
                writer
                    .grow(*key, *closed, &decode(tail)?)
                    .map_err(|e| e.to_string())?;
            }
            Upload::Environment {
                id,
                width,
                height,
                rgbe,
            } => {
                writer
                    .environment(*id, *width, *height, &decode(rgbe)?)
                    .map_err(|e| e.to_string())?;
            }
        }
    }
    for frame in &spec.frames {
        let cameras = frame
            .cameras
            .iter()
            .map(|camera| {
                Ok(Camera {
                    key: camera.key,
                    width: camera.width,
                    height: camera.height,
                    view: decode(&camera.view)?,
                    records: decode(&camera.records)?,
                })
            })
            .collect::<Result<Vec<_>, String>>()?;
        writer
            .frame(
                &decode(&frame.view)?,
                &decode(&frame.records)?,
                frame.repeat,
                &cameras,
            )
            .map_err(|e| e.to_string())?;
    }
    for note in &spec.notes {
        writer.note(note);
    }
    if let Some(sound) = &spec.sound {
        writer.sound(&decode(sound)?);
    }
    writer.end(spec.failed);
    Ok(writer.into_bytes())
}

fn demo() -> Result<Vec<u8>, String> {
    let width = 640;
    let height = 360;
    let (points, subpaths, centroid_area) =
        polygon_path(&[(-2.0, -1.25), (2.0, -1.25), (2.0, 1.25), (-2.0, 1.25)]);
    let mut writer = TakeWriter::new();
    writer
        .start(width, height, 30.0)
        .map_err(|e| e.to_string())?;
    writer
        .path(1, centroid_area, &points, &subpaths)
        .map_err(|e| e.to_string())?;
    let view = view_2d(width, height, 14.222_222, 8.0, [0.03, 0.03, 0.04, 1.0]);
    let record = Record::filled_path(1, 4, [0.12, 0.55, 1.0, 1.0]);
    writer
        .frame(&view, &record.to_bytes(), 1, &[])
        .map_err(|e| e.to_string())?;
    writer.end(false);
    Ok(writer.into_bytes())
}

fn usage() -> ! {
    eprintln!("usage: manimgx-take <encode SPEC.json [OUT]|demo [OUT]|inspect TAKE>");
    std::process::exit(2);
}

fn write_output(path: Option<&str>, data: &[u8]) -> Result<(), String> {
    match path {
        Some(path) if path != "-" => {
            fs::write(path, data).map_err(|e| format!("write {path}: {e}"))
        }
        _ => io::stdout()
            .write_all(data)
            .map_err(|e| format!("stdout: {e}")),
    }
}

fn main() {
    if let Err(error) = run() {
        eprintln!("manimgx-take: {error}");
        std::process::exit(1);
    }
}

fn run() -> Result<(), String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("encode") => {
            let source = args.get(1).ok_or("encode needs SPEC.json")?;
            let spec: Spec = serde_json::from_slice(
                &fs::read(source).map_err(|e| format!("read {source}: {e}"))?,
            )
            .map_err(|e| format!("parse {source}: {e}"))?;
            let take = encode_spec(&spec)?;
            write_output(args.get(2).map(String::as_str), &take)
        }
        Some("demo") => {
            let take = demo()?;
            write_output(args.get(1).map(String::as_str), &take)
        }
        Some("inspect") => {
            let source = args.get(1).ok_or("inspect needs TAKE")?;
            let data = fs::read(source).map_err(|e| format!("read {source}: {e}"))?;
            let msgs = messages(&data).map_err(|e| e.to_string())?;
            let counts = msgs
                .iter()
                .fold(std::collections::BTreeMap::new(), |mut map, m| {
                    *map.entry(m.op).or_insert(0usize) += 1;
                    map
                });
            println!(
                "{}",
                serde_json::json!({
                    "bytes": data.len(),
                    "messages": msgs.len(),
                    "ops": counts,
                    "first_op": msgs.first().map(|m| m.op),
                    "last_op": msgs.last().map(|m| m.op),
                })
            );
            Ok(())
        }
        _ => usage(),
    }
}
