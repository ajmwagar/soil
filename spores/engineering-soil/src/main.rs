// SPDX-License-Identifier: MIT OR Apache-2.0
//! Soil bootstrap interpreter as a `wasm32-wasip2` command.
//!
//! Wasmtime links the `wasi:cli` and `wasi:io` imports. This binary maps the
//! dynamic Soil `host-call` names onto those imports. It is the temporary
//! runner until the Soil compiler emits direct WIT imports.

use std::cell::RefCell;
use std::path::PathBuf;

wit_bindgen::generate!({ path: "wit", world: "host", generate_all });

use anyhow::{Result, bail};
use soil_lang::sexp::Value;
use soil_lang::{Host, Runtime};

use wasip2::io::poll::Pollable;
use wasip2::io::streams::{InputStream, OutputStream, StreamError};

struct WasmHost {
    stdin: Option<InputStream>,
    stdout: Option<OutputStream>,
    stderr: Option<OutputStream>,
    pollables: Vec<Pollable>,
}

impl WasmHost {
    fn new() -> Self {
        Self {
            stdin: None,
            stdout: None,
            stderr: None,
            pollables: Vec::new(),
        }
    }

    fn stdin(&mut self) -> &InputStream {
        self.stdin.get_or_insert_with(wasip2::cli::stdin::get_stdin)
    }

    fn stdout(&mut self) -> &OutputStream {
        self.stdout
            .get_or_insert_with(wasip2::cli::stdout::get_stdout)
    }

    fn stderr(&mut self) -> &OutputStream {
        self.stderr
            .get_or_insert_with(wasip2::cli::stderr::get_stderr)
    }
}

fn ok(value: Value) -> Value {
    Value::List(vec![Value::Symbol("ok".into()), value])
}

fn err(message: impl ToString) -> Value {
    Value::List(vec![
        Value::Symbol("err".into()),
        Value::String(message.to_string()),
    ])
}

fn stream_error(error: StreamError) -> Value {
    err(format!("{error:?}"))
}

fn bytes(value: &Value) -> Result<Vec<u8>, String> {
    let Some(items) = value.as_list() else {
        return Err("bytes: expected a list".into());
    };
    items
        .iter()
        .map(|item| match item {
            Value::Int(byte) if (0..=255).contains(byte) => Ok(*byte as u8),
            _ => Err("bytes: expected integers in 0..=255".into()),
        })
        .collect()
}

fn byte_list(bytes: impl IntoIterator<Item = u8>) -> Value {
    Value::List(bytes.into_iter().map(|byte| Value::Int(i64::from(byte))).collect())
}

/// WASI `output-stream.blocking-write-and-flush` accepts at most 4096 bytes.
/// Soil may hand us an arbitrarily large string (a large plot, table, or
/// serialized result); split it into contract-sized writes instead of trapping
/// the whole image runtime. See wasi-io `io.wit`: "Perform a write of up to
/// 4096 bytes, and then flush the stream."
const MAX_WASI_WRITE: usize = 4096;

fn write_all<E>(
    data: &[u8],
    mut write: impl FnMut(&[u8]) -> std::result::Result<(), E>,
) -> std::result::Result<(), E> {
    for chunk in data.chunks(MAX_WASI_WRITE) {
        write(chunk)?;
    }
    Ok(())
}

const EMBEDDED: &[(&str, &str)] = &[
    ("std/bindings/wasi-io.generated.soil", include_str!("../../../std/bindings/wasi-io.generated.soil")),
    ("std/bindings/wasi-cli.generated.soil", include_str!("../../../std/bindings/wasi-cli.generated.soil")),
    ("std/wasi/stdio.soil", include_str!("../../../std/wasi/stdio.soil")),
    ("std/wasi/fs.soil", include_str!("../../../std/wasi/fs.soil")),
    ("core/json.soil", include_str!("../../../core/json.soil")),
    ("core/image.soil", include_str!("../../../core/image.soil")),
    ("tools/image/main.soil", include_str!("../../../tools/image/main.soil")),
    ("std/bindings/fpl-engineering.generated.soil", include_str!("../../../std/bindings/fpl-engineering.generated.soil")),
    ("lib/mu.soil", include_str!("../../../lib/mu.soil")),
    ("lib/mu_api.soil", include_str!("../../../lib/mu_api.soil")),
    ("packages/engineering/lib/engineering.soil", include_str!("../../../packages/engineering/lib/engineering.soil")),
    ("lib/symbolic.soil", include_str!("../lib/symbolic.soil")),
];

fn kv(key: &str, value: Value) -> Value {
    Value::List(vec![Value::Keyword(key.into()), value])
}

fn obj(pairs: Vec<(&str, Value)>) -> Value {
    Value::List(pairs.into_iter().map(|(key, value)| kv(key, value)).collect())
}

fn field<'a>(list: &'a [Value], key: &str) -> Result<&'a Value, String> {
    for item in list {
        if let Some(pair) = item.as_list() {
            if pair.first().and_then(Value::as_keyword) == Some(key) {
                return pair.get(1).ok_or_else(|| format!("field {key} has no value"));
            }
        }
    }
    Err(format!("missing field {key}"))
}

fn request_list(args: &[Value]) -> Result<&[Value], String> {
    args.first().and_then(Value::as_list).ok_or_else(|| "request must be a list".to_string())
}

fn string_field(list: &[Value], key: &str) -> Result<String, String> {
    field(list, key)?.as_str().map(str::to_owned).ok_or_else(|| format!("{key} must be a string"))
}

fn optional_string_field(list: &[Value], key: &str) -> Option<String> {
    field(list, key).ok().and_then(Value::as_str).map(str::to_owned)
}

fn number_field(list: &[Value], key: &str) -> Result<f64, String> {
    field(list, key)?.as_f64().ok_or_else(|| format!("{key} must be a number"))
}

fn optional_number_field(list: &[Value], key: &str) -> Option<f64> {
    field(list, key).ok().and_then(Value::as_f64)
}

fn u32_field(list: &[Value], key: &str, default: u32) -> u32 {
    field(list, key).ok().and_then(Value::as_f64).map(|value| value.max(0.0) as u32).unwrap_or(default)
}

fn limits_from(value: &Value) -> fpl::engineering::native::Limits {
    let list = value.as_list().unwrap_or(&[]);
    fpl::engineering::native::Limits {
        max_input_bytes: u32_field(list, "max-input-bytes", 1_048_576),
        max_output_bytes: u32_field(list, "max-output-bytes", 4_194_304),
        timeout_ms: u32_field(list, "timeout-ms", 120_000),
    }
}

fn joint(value: fpl::engineering::native::JointPosition) -> Value {
    obj(vec![
        ("x-mm", Value::Float(value.x_mm)),
        ("y-mm", Value::Float(value.y_mm)),
        ("z-mm", Value::Float(value.z_mm)),
    ])
}

fn pose(value: fpl::engineering::native::Pose) -> Value {
    obj(vec![
        ("x-mm", Value::Float(value.x_mm)),
        ("y-mm", Value::Float(value.y_mm)),
        ("z-mm", Value::Float(value.z_mm)),
        ("qw", Value::Float(value.qw)),
        ("qx", Value::Float(value.qx)),
        ("qy", Value::Float(value.qy)),
        ("qz", Value::Float(value.qz)),
    ])
}

fn pose_from(value: &Value) -> Result<fpl::engineering::native::Pose, String> {
    let list = value.as_list().ok_or_else(|| "pose must be a list".to_string())?;
    Ok(fpl::engineering::native::Pose {
        x_mm: number_field(list, "x-mm")?,
        y_mm: number_field(list, "y-mm")?,
        z_mm: number_field(list, "z-mm")?,
        qw: number_field(list, "qw")?,
        qx: number_field(list, "qx")?,
        qy: number_field(list, "qy")?,
        qz: number_field(list, "qz")?,
    })
}

fn engineering_call(_interface: &str, function: &str, args: &[Value]) -> Result<Value, String> {
    use fpl::engineering::native as eng;
    let request = if args.len() == 1 {
        args[0].as_list().unwrap_or(args)
    } else {
        args
    };
    let limits = limits_from(field(request, "limits").unwrap_or(&Value::Nil));
    match function {
        "geometry" => {
            let result = eng::geometry(&eng::GeometryRequest {
                design_ron: string_field(request, "design-ron")?,
                label: optional_string_field(request, "label").unwrap_or_else(|| "design".into()),
                limits,
            }).map_err(|error| format!("{error:?}"))?;
            Ok(obj(vec![
                ("schema", Value::String(result.schema)),
                ("provider", Value::String(result.provider)),
                ("design-sha256", Value::String(result.design_sha256)),
                ("mesh-content-hash", Value::String(result.mesh_content_hash)),
                ("geometry-json", Value::String(result.geometry_json)),
                ("scene-json", Value::String(result.scene_json)),
            ]))
        }
        "stackup" => {
            let result = eng::stackup(&eng::StackupRequest {
                outer_d_mm: number_field(request, "outer-d-mm")?,
                inner_d_mm: number_field(request, "inner-d-mm")?,
                pitch_mm: optional_number_field(request, "pitch-mm"),
                tolerance_class: string_field(request, "tolerance-class")?,
                limits,
            }).map_err(|error| format!("{error:?}"))?;
            Ok(obj(vec![
                ("schema", Value::String(result.schema)),
                ("provider", Value::String(result.provider)),
                ("tolerance-class", Value::String(result.tolerance_class)),
                ("nominal-clearance-mm", Value::Float(result.nominal_clearance_mm)),
                ("worst-clearance-mm", Value::Float(result.worst_clearance_mm)),
                ("worst-mismatch-mm", Value::Float(result.worst_mismatch_mm)),
                ("diameter-tolerance-mm", Value::Float(result.diameter_tolerance_mm)),
                ("pitch-tolerance-mm", Value::Float(result.pitch_tolerance_mm)),
                ("assembles", Value::Bool(result.assembles)),
                ("margin-mm", Value::Float(result.margin_mm)),
            ]))
        }
        "forward-kinematics" => {
            let result = eng::forward_kinematics(eng::FkRequest {
                link1_mm: number_field(request, "link1-mm")?,
                link2_mm: number_field(request, "link2-mm")?,
                q1_rad: number_field(request, "q1-rad")?,
                q2_rad: number_field(request, "q2-rad")?,
                limits,
            }).map_err(|error| format!("{error:?}"))?;
            Ok(obj(vec![
                ("schema", Value::String(result.schema)),
                ("provider", Value::String(result.provider)),
                ("model", Value::String(result.model)),
                ("pose", pose(result.pose)),
            ]))
        }
        "inverse-kinematics" => {
            let target = pose_from(field(request, "target")?)?;
            let result = eng::inverse_kinematics(eng::IkRequest {
                link1_mm: number_field(request, "link1-mm")?,
                link2_mm: number_field(request, "link2-mm")?,
                target,
                initial_q1_rad: number_field(request, "initial-q1-rad")?,
                initial_q2_rad: number_field(request, "initial-q2-rad")?,
                max_iterations: u32_field(request, "max-iterations", 200),
                position_tolerance_mm: number_field(request, "position-tolerance-mm")?,
                orientation_tolerance_rad: number_field(request, "orientation-tolerance-rad")?,
                limits,
            }).map_err(|error| format!("{error:?}"))?;
            Ok(obj(vec![
                ("schema", Value::String(result.schema)),
                ("provider", Value::String(result.provider)),
                ("model", Value::String(result.model)),
                ("q1-rad", Value::Float(result.q1_rad)),
                ("q2-rad", Value::Float(result.q2_rad)),
                ("iterations", Value::Int(i64::from(result.iterations))),
                ("position-error-mm", Value::Float(result.position_error_mm)),
                ("orientation-error-rad", Value::Float(result.orientation_error_rad)),
                ("converged", Value::Bool(result.converged)),
                ("pose", pose(result.pose)),
            ]))
        }
        "articulation" => {
            let samples = eng::articulation(eng::ArticulationRequest {
                link1_mm: number_field(request, "link1-mm")?,
                link2_mm: number_field(request, "link2-mm")?,
                q1_start_rad: number_field(request, "q1-start-rad")?,
                q2_start_rad: number_field(request, "q2-start-rad")?,
                q1_end_rad: number_field(request, "q1-end-rad")?,
                q2_end_rad: number_field(request, "q2-end-rad")?,
                count: u32_field(request, "count", 32),
                limits,
            }).map_err(|error| format!("{error:?}"))?;
            Ok(Value::List(samples.into_iter().map(|sample| obj(vec![
                ("u", Value::Float(sample.u)),
                ("q1-rad", Value::Float(sample.q1_rad)),
                ("q2-rad", Value::Float(sample.q2_rad)),
                ("base", joint(sample.base)),
                ("elbow", joint(sample.elbow)),
                ("end", joint(sample.end)),
            ])).collect()))
        }
        _ => Err(format!("unknown engineering function {function}")),
    }
}


fn symbolic_limits(value: &Value) -> fpl::symbolic::math::Limits {
    let list = value.as_list().unwrap_or(&[]);
    fpl::symbolic::math::Limits {
        max_expression_bytes: u32_field(list, "max-expression-bytes", 1_048_576),
        max_result_bytes: u32_field(list, "max-result-bytes", 1_048_576),
        max_terms: u32_field(list, "max-terms", 10_000),
        timeout_ms: u32_field(list, "timeout-ms", 10_000),
    }
}

fn symbolic_outcome(value: fpl::symbolic::math::Outcome) -> Value {
    obj(vec![
        ("expression", Value::String(value.expression)),
        ("latex", value.latex.map_or(Value::Nil, Value::String)),
        ("precision", Value::Symbol(match value.precision {
            fpl::symbolic::math::Precision::Exact => "exact",
            fpl::symbolic::math::Precision::Approximate => "approximate",
        }.into())),
        ("numeric", value.numeric.map_or(Value::Nil, Value::Float)),
    ])
}

fn symbolic_call(_interface: &str, function: &str, args: &[Value]) -> Result<Value, String> {
    use fpl::symbolic::math as sym;
    let limits = symbolic_limits(args.get(2).unwrap_or(&Value::Nil));
    match function {
        "derivative" => {
            let expression = args.first().and_then(Value::as_str).ok_or("expression must be a string")?;
            let variable = args.get(1).and_then(Value::as_str).ok_or("variable must be a string")?;
            sym::derivative(expression, variable, limits)
                .map(symbolic_outcome)
                .map_err(|error| format!("{error:?}"))
        }
        "simplify" => {
            let expression = args.first().and_then(Value::as_str).ok_or("expression must be a string")?;
            sym::simplify(expression, limits)
                .map(symbolic_outcome)
                .map_err(|error| format!("{error:?}"))
        }
        "evaluate" => {
            let expression = args.first().and_then(Value::as_str).ok_or("expression must be a string")?;
            let assignments = args.get(1).and_then(Value::as_list).unwrap_or(&[]);
            let values = assignments
                .iter()
                .filter_map(|item| item.as_list())
                .map(|item| {
                    Ok(sym::Assignment {
                        name: string_field(item, "name")?,
                        value: number_field(item, "value")?,
                    })
                })
                .collect::<Result<Vec<_>, String>>()?;
            sym::evaluate(expression, &values, limits)
                .map(symbolic_outcome)
                .map_err(|error| format!("{error:?}"))
        }
        _ => Err(format!("unknown symbolic function {function}")),
    }
}

impl Host for WasmHost {
    fn granted(&self, interface: &str, function: &str) -> bool {
        if interface == "fpl:engineering" || interface == "fpl:engineering/native" { return matches!(function, "geometry" | "stackup" | "forward-kinematics" | "inverse-kinematics" | "articulation"); }
        if interface == "fpl:symbolic/math" { return matches!(function, "derivative" | "simplify" | "evaluate"); }
        matches!(
            (interface, function),
            ("wasi:cli/stdin", "get-stdin")
                | ("wasi:cli/stdout", "get-stdout")
                | ("wasi:cli/stderr", "get-stderr")
                | ("wasi:io/streams", "input-stream.blocking-read")
                | ("wasi:io/streams", "output-stream.blocking-write-and-flush")
                | ("wasi:io/streams", "output-stream.blocking-flush")
                | ("wasi:filesystem", "read")
                | ("wasi:filesystem", "write")
                | ("wasi:filesystem", "list")
                | ("wasi:filesystem", "mkdir")
                | ("wasi:clocks/monotonic-clock", "now")
                | ("wasi:clocks/monotonic-clock", "resolution")
                | ("wasi:clocks/wall-clock", "now")
                | ("wasi:clocks/wall-clock", "resolution")
                | ("wasi:clocks/monotonic-clock", "subscribe-duration")
                | ("wasi:io/poll", "poll")
        )
    }

    fn call(
        &mut self,
        interface: &str,
        function: &str,
        args: &[Value],
    ) -> std::result::Result<Value, String> {
        if interface == "fpl:engineering" || interface == "fpl:engineering/native" { return engineering_call(interface, function, args); }
        if interface == "fpl:symbolic/math" { return symbolic_call(interface, function, args); }
        match (interface, function) {
            ("wasi:cli/stdin", "get-stdin") => {
                self.stdin();
                Ok(Value::Int(1))
            }
            ("wasi:cli/stdout", "get-stdout") => {
                self.stdout();
                Ok(Value::Int(2))
            }
            ("wasi:cli/stderr", "get-stderr") => {
                self.stderr();
                Ok(Value::Int(3))
            }
            ("wasi:io/streams", "input-stream.blocking-read") => {
                let handle = args.first().and_then(Value::as_f64).unwrap_or(0.0);
                let len = args.get(1).and_then(Value::as_f64).unwrap_or(0.0) as u64;
                if handle != 1.0 {
                    return Ok(err("unknown input stream"));
                }
                Ok(match self.stdin().blocking_read(len) {
                    Ok(data) => ok(byte_list(data)),
                    Err(error) => stream_error(error),
                })
            }
            ("wasi:io/streams", "output-stream.blocking-write-and-flush") => {
                let handle = args.first().and_then(Value::as_f64).unwrap_or(0.0);
                let Some(contents) = args.get(1) else {
                    return Ok(err("write needs bytes"));
                };
                let data = bytes(contents)?;
                let result = match handle {
                    2.0 => write_all(&data, |chunk| {
                        self.stdout().blocking_write_and_flush(chunk)
                    }),
                    3.0 => write_all(&data, |chunk| {
                        self.stderr().blocking_write_and_flush(chunk)
                    }),
                    _ => return Ok(err("unknown output stream")),
                };
                Ok(match result {
                    Ok(()) => ok(Value::Bool(true)),
                    Err(error) => stream_error(error),
                })
            }
            ("wasi:clocks/monotonic-clock", "now") => {
                Ok(Value::Int(wasip2::clocks::monotonic_clock::now() as i64))
            }
            ("wasi:clocks/monotonic-clock", "resolution") => Ok(Value::Int(
                wasip2::clocks::monotonic_clock::resolution() as i64,
            )),
            ("wasi:clocks/wall-clock", "now") => {
                let clock = wasip2::clocks::wall_clock::now();
                Ok(Value::List(vec![
                    Value::List(vec![
                        Value::Keyword("seconds".into()),
                        Value::Int(clock.seconds as i64),
                    ]),
                    Value::List(vec![
                        Value::Keyword("nanoseconds".into()),
                        Value::Int(i64::from(clock.nanoseconds)),
                    ]),
                ]))
            }
            ("wasi:clocks/wall-clock", "resolution") => {
                let clock = wasip2::clocks::wall_clock::resolution();
                Ok(Value::List(vec![
                    Value::List(vec![
                        Value::Keyword("seconds".into()),
                        Value::Int(clock.seconds as i64),
                    ]),
                    Value::List(vec![
                        Value::Keyword("nanoseconds".into()),
                        Value::Int(i64::from(clock.nanoseconds)),
                    ]),
                ]))
            }
            ("wasi:clocks/monotonic-clock", "subscribe-duration") => {
                let duration = args.first().and_then(Value::as_f64).unwrap_or(0.0) as u64;
                let pollable = wasip2::clocks::monotonic_clock::subscribe_duration(duration);
                self.pollables.push(pollable);
                Ok(Value::Int(self.pollables.len() as i64))
            }
            ("wasi:io/poll", "poll") => {
                let Some(handles) = args.first().and_then(Value::as_list) else {
                    return Ok(err("poll needs a list of pollables"));
                };
                let mut refs = Vec::with_capacity(handles.len());
                for handle in handles {
                    let Some(handle) = handle.as_f64() else {
                        return Ok(err("poll handles must be integers"));
                    };
                    let Some(pollable) = self.pollables.get(handle as usize - 1) else {
                        return Ok(err("unknown pollable handle"));
                    };
                    refs.push(pollable);
                }
                Ok(Value::List(
                    wasip2::io::poll::poll(&refs)
                        .into_iter()
                        .map(|index| Value::Int(i64::from(index)))
                        .collect(),
                ))
            }
            ("wasi:filesystem", "list") => {
                let path = args.first().and_then(Value::as_str).unwrap_or_default();
                let dir = std::path::Path::new(path);
                let entries = match std::fs::read_dir(dir) {
                    Ok(entries) => entries,
                    Err(error) => return Ok(err(format!("list {path}: {error}"))),
                };
                let mut values = Vec::new();
                for entry in entries.flatten() {
                    let path = entry.path();
                    let name = entry.file_name().to_string_lossy().into_owned();
                    let is_dir = entry.file_type().map(|kind| kind.is_dir()).unwrap_or(false);
                    values.push(Value::List(vec![
                        Value::List(vec![Value::Keyword("name".into()), Value::String(name)]),
                        Value::List(vec![
                            Value::Keyword("path".into()),
                            Value::String(path.to_string_lossy().into_owned()),
                        ]),
                        Value::List(vec![
                            Value::Keyword("dir".into()),
                            Value::Bool(is_dir),
                        ]),
                    ]));
                }
                Ok(ok(Value::List(values)))
            }
            ("wasi:filesystem", "mkdir") => {
                let path = args.first().and_then(Value::as_str).unwrap_or_default();
                Ok(match std::fs::create_dir(path) {
                    Ok(()) => ok(Value::Bool(true)),
                    Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
                        ok(Value::Bool(false))
                    }
                    Err(error) => err(format!("mkdir {path}: {error}")),
                })
            }
            ("wasi:filesystem", "read") => {
                let path = args.first().and_then(Value::as_str).unwrap_or_default();
                Ok(match std::fs::read(path) {
                    Ok(data) => ok(Value::String(String::from_utf8_lossy(&data).into_owned())),
                    Err(error) => err(format!("read {path}: {error}")),
                })
            }
            ("wasi:filesystem", "write") => {
                let path = args.first().and_then(Value::as_str).unwrap_or_default();
                let Some(contents) = args.get(1) else {
                    return Ok(err("write needs bytes"));
                };
                let data = bytes(contents)?;
                Ok(match std::fs::write(path, data) {
                    Ok(()) => ok(Value::Bool(true)),
                    Err(error) => err(format!("write {path}: {error}")),
                })
            }
            ("wasi:io/streams", "output-stream.blocking-flush") => {
                let handle = args.first().and_then(Value::as_f64).unwrap_or(0.0);
                let result = match handle {
                    2.0 => self.stdout().blocking_flush(),
                    3.0 => self.stderr().blocking_flush(),
                    _ => return Ok(err("unknown output stream")),
                };
                Ok(match result {
                    Ok(()) => ok(Value::Bool(true)),
                    Err(error) => stream_error(error),
                })
            }
            _ => Err(format!("no runner binding for {interface}/{function}")),
        }
    }
}

fn main() -> Result<()> {
    let mut prelude = std::env::var_os("SOIL_PRELUDE").map(PathBuf::from);
    let mut call = Some("main".to_string());
    let mut files = Vec::new();
    let mut program_args = Vec::new();
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--prelude" => {
                prelude = Some(PathBuf::from(
                    args.next()
                        .ok_or_else(|| anyhow::anyhow!("--prelude needs a path"))?,
                ));
            }
            "--call" => {
                call = Some(
                    args.next()
                        .ok_or_else(|| anyhow::anyhow!("--call needs a name"))?,
                );
            }
            "--no-call" => call = None,
            "--arg" => {
                program_args.push(
                    args.next()
                        .ok_or_else(|| anyhow::anyhow!("--arg needs a value"))?,
                );
            }
            "--" => {
                program_args.extend(args.by_ref());
                break;
            }
            "-h" | "--help" => {
                println!(
                    "usage: soil-wasm [--prelude PATH] [--call NAME] [--arg VALUE]... FILE... [-- ARG...]"
                );
                return Ok(());
            }
            other if other.starts_with('-') => bail!("unknown option {other}"),
            file => files.push(PathBuf::from(file)),
        }
    }
    let _ = prelude;
    let mut runtime = Runtime::new(Box::new(WasmHost::new()));
    runtime.set_args(program_args);
    runtime.load_source(include_str!("../../../core/prelude.soil"), Some("core/prelude.soil"))?;
    for (name, source) in EMBEDDED {
        runtime.load_source(source, Some(name))?;
    }
    for file in &files {
        runtime.load_file(file)?;
    }
    if let Some(name) = call {
        let value = runtime.call(&name, &[])?;
        if !matches!(value, Value::Nil) {
            println!("{value}");
        }
    }
    Ok(())
}


// ---------------------------------------------------------------------------
// Persistent native image source surface
// ---------------------------------------------------------------------------

use crate::exports::loam::image::source::{Guest as SourceGuest, Limits};

struct ImageRuntime {
    runtime: Runtime,
    cells: Vec<String>,
}

thread_local! {
    static IMAGE_RUNTIME: RefCell<Option<ImageRuntime>> = const { RefCell::new(None) };
}

fn new_image_runtime() -> ImageRuntime {
    let mut runtime = Runtime::new(Box::new(WasmHost::new()));
    runtime
        .load_source(include_str!("../../../core/prelude.soil"), Some("core/prelude.soil"))
        .expect("load core prelude");
    for (name, source) in EMBEDDED {
        runtime.load_source(source, Some(name)).expect("load embedded image source");
    }
    ImageRuntime { runtime, cells: Vec::new() }
}

fn with_image<T>(f: impl FnOnce(&mut ImageRuntime) -> Result<T, String>) -> Result<T, String> {
    IMAGE_RUNTIME.with(|slot| {
        let mut slot = slot.borrow_mut();
        if slot.is_none() {
            *slot = Some(new_image_runtime());
        }
        f(slot.as_mut().expect("image runtime initialized"))
    })
}

fn hex_encode(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

fn hex_decode(text: &str) -> Result<Vec<u8>, String> {
    if text.len() % 2 != 0 {
        return Err("invalid".to_string());
    }
    let mut out = Vec::with_capacity(text.len() / 2);
    let bytes = text.as_bytes();
    for pair in bytes.chunks(2) {
        let value = std::str::from_utf8(pair).map_err(|error| format!("{error:#}"))?;
        out.push(u8::from_str_radix(value, 16).map_err(|error| format!("{error:#}"))?);
    }
    Ok(out)
}

fn encode_checkpoint(cells: &[String]) -> String {
    let mut out = String::new();
    for cell in cells {
        out.push_str(&cell.len().to_string());
        out.push('\n');
        out.push_str(cell);
    }
    hex_encode(out.as_bytes())
}

fn decode_checkpoint(text: &str) -> Result<Vec<String>, String> {
    let text = String::from_utf8(hex_decode(text)?).map_err(|error| format!("{error:#}"))?;
    let mut cells = Vec::new();
    let mut rest = text.as_str();
    while !rest.is_empty() {
        let Some((length, tail)) = rest.split_once('\n') else {
            return Err("invalid".to_string());
        };
        let length: usize = length.parse().map_err(|error| format!("{error:#}"))?;
        if tail.len() < length {
            return Err("invalid".to_string());
        }
        cells.push(tail[..length].to_string());
        rest = &tail[length..];
    }
    Ok(cells)
}

struct Component;

impl SourceGuest for Component {
    fn eval(session: String, source: String, limits: Limits) -> Result<String, String> {
        let _ = session;
        if source.len() > limits.max_source_bytes as usize {
            return Err("limits-exceeded".to_string());
        }
        let _ = limits.timeout_ms;
        with_image(|image| match image.runtime.load_source(&source, Some("<cell>")) {
            Ok(value) => {
                image.cells.push(source);
                Ok(if matches!(value, Value::Nil) {
                    "nil".to_string()
                } else {
                    format!("{value}")
                })
            }
            Err(error) => Err(format!("{error:#}")),
        })
    }

    fn checkpoint(session: String) -> Result<String, String> {
        let _ = session;
        with_image(|image| Ok(encode_checkpoint(&image.cells)))
    }

    fn restore(session: String, checkpoint: String) -> Result<String, String> {
        let _ = session;
        let cells = decode_checkpoint(&checkpoint)?;
        let mut runtime = new_image_runtime();
        for (index, cell) in cells.iter().enumerate() {
            runtime
                .runtime
                .load_source(cell, Some(&format!("<restore-{index}>")))
                .map_err(|error| format!("{error:#}"))?;
        }
        let count = cells.len();
        runtime.cells = cells;
        IMAGE_RUNTIME.with(|slot| *slot.borrow_mut() = Some(runtime));
        Ok(format!("restored {count} cells"))
    }

    fn attach(session: String) -> Result<String, String> {
        let _ = session;
        with_image(|image| Ok(format!("attached; {} retained cells", image.cells.len())))
    }
}

export!(Component);

#[cfg(test)]
mod tests {
    use super::{MAX_WASI_WRITE, write_all};
    use std::convert::Infallible;

    #[test]
    fn splits_oversized_writes_into_wasi_sized_chunks() {
        let data = vec![b'x'; MAX_WASI_WRITE * 3 + 17];
        let mut chunks = Vec::new();
        write_all::<Infallible>(&data, |chunk| {
            chunks.push(chunk.to_vec());
            Ok(())
        })
        .unwrap();
        assert_eq!(chunks.len(), 4);
        assert!(chunks.iter().all(|chunk| chunk.len() <= MAX_WASI_WRITE));
        assert_eq!(chunks.iter().map(Vec::len).sum::<usize>(), data.len());
        assert_eq!(chunks.concat(), data);
    }

    #[test]
    fn empty_write_is_a_noop() {
        let mut calls = 0;
        write_all::<Infallible>(&[], |_chunk| {
            calls += 1;
            Ok(())
        })
        .unwrap();
        assert_eq!(calls, 0);
    }

    #[test]
    fn stops_at_first_write_error() {
        let data = vec![0u8; MAX_WASI_WRITE * 3];
        let mut calls = 0;
        let result = write_all(&data, |_chunk| {
            calls += 1;
            Err("stream closed")
        });
        assert_eq!(result, Err("stream closed"));
        assert_eq!(calls, 1);
    }
}
