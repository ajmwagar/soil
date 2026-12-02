# manimgx-take

A low-level, **Python-free** writer and inspector for ManimGX's take stream. A take is
the engine's own recording: uploads keyed by content, then frames (a camera view and
one 336-byte record per object), notes, sound and an end. This Spore does not run a
ManimGX scene and does not render; it gives Soil/Rust callers the take boundary.

## CLI

```sh
manimgx-take demo take.bin
manimgx-take inspect take.bin
manimgx-take encode spec.json take.bin
```

`demo` writes one filled rectangle (640×360) and is a smoke test. `inspect` validates
message framing without decoding arrays.

## Rust API

```rust
use manimgx_take::{TakeWriter, Record, view_2d, polygon_path};

let (points, subpaths, centroid) = polygon_path(&[(-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)]);
let mut writer = TakeWriter::new();
writer.start(640, 360, 30.0)?;
writer.path(1, centroid, &points, &subpaths)?;
let view = view_2d(640, 360, 14.222_222, 8.0, [0.0, 0.0, 0.0, 1.0]);
writer.frame(&view, &Record::filled_path(1, 4, [0.1, 0.5, 1.0, 1.0]).to_bytes(), 1, &[])?;
writer.end(false);
let bytes = writer.into_bytes();
```

The public API is deliberately below scenes and animation: the caller supplies geometry,
view bytes and record bytes. `Record` and `view_2d` remove the most error-prone packing.

## Spec format

```json
{
  "width": 640,
  "height": 360,
  "fps": 30,
  "uploads": [
    {"kind":"path","key":1,"centroid_area":[0,0,0,0,0,20],
     "points":"<base64 f64 x,y,z × 4 per curve>",
     "subpaths":"<base64 u32 first,end,closed,0>"},
    {"kind":"points","key":2,"vertices":"<base64 f32 x,y,z,0>"},
    {"kind":"rows","key":3,"rows":"<base64 f32 RGBA rows>"},
    {"kind":"texture","key":4,"width":2,"height":2,"rgba":"<base64>"},
    {"kind":"array","key":5,"array_kind":"mesh-triangles","data":"<base64>"}
  ],
  "frames": [
    {"view":"<base64 188 f32>","records":"<base64 336-byte records>","repeat":1,"cameras":[]}
  ],
  "notes": ["{\"section\":\"intro\"}"],
  "sound": "<base64 WAV/MP3>",
  "failed": false
}
```

All arrays are canonical little-endian bytes. The writer applies ManimGX's float ordering
and lane/byte transposition, then wraps the result in a zstd raw-block frame. Raw blocks
are valid zstd; compression is intentionally deferred.

## Boundaries

- No Python, no Pyodide, no ManimGX scene interpreter.
- No renderer: a consumer uses ManimGX's player/replay or another take consumer.
- No arbitrary process execution.
- The take format is ManimGX format `1`; a version change is a breaking change.

Validated by rendering the `demo` take through ManimGX 0.1.1's `Replay` and by Rust
round-trip tests for zstd, records, framing and path packing.
