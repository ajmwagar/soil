//! Small command consumer for the installed `fpl:engineering/native` plugin.
//!
//! Usage: `engineering <operation> [request.json|-]`
//! The request file is JSON. The command contains no engineering math; it only
//! parses the file into typed WIT values and prints the provider's JSON result.

wit_bindgen::generate!({
    path: "wit",
    world: "client",
    generate_all,
});

use fpl::engineering::native::{
    self, ArticulationRequest, Error, FkRequest, GeometryRequest, IkRequest, Limits, Pose,
    StackupRequest,
};
use serde_json::{Value, json};

struct Component;

fn limits() -> Limits {
    Limits {
        max_input_bytes: 1_048_576,
        max_output_bytes: 4_194_304,
        timeout_ms: 120_000,
    }
}

fn fail(error: Error) -> ! {
    println!("{}", json!({"ok": false, "error": format!("{error:?}")}));
    std::process::exit(2)
}

fn read_request(args: &[String]) -> Value {
    let path = args.get(1).map(String::as_str).unwrap_or("-");
    let text = if path == "-" {
        let mut text = String::new();
        std::io::Read::read_to_string(&mut std::io::stdin(), &mut text).unwrap_or_else(|_| fail(Error::Io));
        text
    } else {
        // The Loam command sandbox does not preopen arbitrary host paths, so a
        // caller may pass the request JSON itself. A readable relative path is
        // still accepted for direct local testing.
        std::fs::read_to_string(path).unwrap_or_else(|_| path.to_string())
    };
    serde_json::from_str(&text).unwrap_or_else(|_| fail(Error::Invalid))
}

fn get_str<'a>(value: &'a Value, key: &str) -> &'a str {
    value.get(key).and_then(Value::as_str).unwrap_or_else(|| fail(Error::Invalid))
}

fn get_f64(value: &Value, key: &str) -> f64 {
    value.get(key).and_then(Value::as_f64).unwrap_or_else(|| fail(Error::Invalid))
}

fn get_u32(value: &Value, key: &str, default: u32) -> u32 {
    value.get(key).and_then(Value::as_u64).unwrap_or(default as u64) as u32
}

fn pose_from(value: &Value) -> Pose {
    Pose {
        x_mm: get_f64(value, "x-mm"),
        y_mm: get_f64(value, "y-mm"),
        z_mm: get_f64(value, "z-mm"),
        qw: get_f64(value, "qw"),
        qx: get_f64(value, "qx"),
        qy: get_f64(value, "qy"),
        qz: get_f64(value, "qz"),
    }
}

fn joint_json(position: fpl::engineering::native::JointPosition) -> Value {
    json!({"x_mm": position.x_mm, "y_mm": position.y_mm, "z_mm": position.z_mm})
}

impl exports::wasi::cli::run::Guest for Component {
    fn run() -> Result<(), ()> {
        let args: Vec<String> = std::env::args().skip(1).collect();
        let Some(operation) = args.first() else {
            fail(Error::Invalid)
        };
        let request = read_request(&args);
        let result = match operation.as_str() {
            "geometry" => native::geometry(&GeometryRequest {
                design_ron: get_str(&request, "design_ron").into(),
                label: request.get("label").and_then(Value::as_str).unwrap_or("design").into(),
                limits: limits(),
            })
            .map(|result| json!({
                "ok": true, "operation": "geometry",
                "schema": result.schema,
                "provider": result.provider,
                "design_sha256": result.design_sha256,
                "mesh_content_hash": result.mesh_content_hash,
                "geometry": serde_json::from_str::<Value>(&result.geometry_json).unwrap(),
                "scene": serde_json::from_str::<Value>(&result.scene_json).unwrap(),
            })),
            "stackup" => {
                let pitch = request.get("pitch_mm").and_then(Value::as_f64);
                native::stackup(&StackupRequest {
                    outer_d_mm: get_f64(&request, "outer_d_mm"),
                    inner_d_mm: get_f64(&request, "inner_d_mm"),
                    pitch_mm: pitch,
                    tolerance_class: get_str(&request, "tolerance_class").into(),
                    limits: limits(),
                })
                .map(|result| json!({
                    "ok": true, "operation": "stackup",
                    "schema": result.schema, "provider": result.provider,
                    "tolerance_class": result.tolerance_class,
                    "nominal_clearance_mm": result.nominal_clearance_mm,
                    "worst_clearance_mm": result.worst_clearance_mm,
                    "worst_mismatch_mm": result.worst_mismatch_mm,
                    "diameter_tolerance_mm": result.diameter_tolerance_mm,
                    "pitch_tolerance_mm": result.pitch_tolerance_mm,
                    "assembles": result.assembles,
                    "margin_mm": result.margin_mm,
                }))
            }
            "fk" => native::forward_kinematics(FkRequest {
                link1_mm: get_f64(&request, "link1_mm"),
                link2_mm: get_f64(&request, "link2_mm"),
                q1_rad: get_f64(&request, "q1_rad"),
                q2_rad: get_f64(&request, "q2_rad"),
                limits: limits(),
            })
            .map(|result| json!({
                "ok": true, "operation": "fk",
                "schema": result.schema, "provider": result.provider, "model": result.model,
                "pose": pose_json(result.pose),
            })),
            "articulation" => native::articulation(ArticulationRequest {
                link1_mm: get_f64(&request, "link1_mm"),
                link2_mm: get_f64(&request, "link2_mm"),
                q1_start_rad: get_f64(&request, "q1_start_rad"),
                q2_start_rad: get_f64(&request, "q2_start_rad"),
                q1_end_rad: get_f64(&request, "q1_end_rad"),
                q2_end_rad: get_f64(&request, "q2_end_rad"),
                count: get_u32(&request, "count", 32),
                limits: limits(),
            })
            .map(|samples| json!({
                "ok": true, "operation": "articulation",
                "samples": samples.into_iter().map(|sample| json!({
                    "u": sample.u,
                    "q1_rad": sample.q1_rad,
                    "q2_rad": sample.q2_rad,
                    "base": joint_json(sample.base),
                    "elbow": joint_json(sample.elbow),
                    "end": joint_json(sample.end),
                })).collect::<Vec<_>>()
            })),
            "ik" => native::inverse_kinematics(IkRequest {
                link1_mm: get_f64(&request, "link1_mm"),
                link2_mm: get_f64(&request, "link2_mm"),
                target: pose_from(request.get("target").unwrap_or_else(|| fail(Error::Invalid))),
                initial_q1_rad: get_f64(&request, "initial_q1_rad"),
                initial_q2_rad: get_f64(&request, "initial_q2_rad"),
                max_iterations: get_u32(&request, "max_iterations", 200),
                position_tolerance_mm: get_f64(&request, "position_tolerance_mm"),
                orientation_tolerance_rad: get_f64(&request, "orientation_tolerance_rad"),
                limits: limits(),
            })
            .map(|result| json!({
                "ok": true, "operation": "ik",
                "schema": result.schema, "provider": result.provider, "model": result.model,
                "q1_rad": result.q1_rad, "q2_rad": result.q2_rad,
                "iterations": result.iterations,
                "position_error_mm": result.position_error_mm,
                "orientation_error_rad": result.orientation_error_rad,
                "converged": result.converged,
                "pose": pose_json(result.pose),
            })),
            _ => fail(Error::Invalid),
        };
        let result = result.unwrap_or_else(|error| fail(error));
        println!("{result}");
        Ok(())
    }
}

fn pose_json(pose: Pose) -> Value {
    json!({
        "x-mm": pose.x_mm, "y-mm": pose.y_mm, "z-mm": pose.z_mm,
        "qw": pose.qw, "qx": pose.qx, "qy": pose.qy, "qz": pose.qz
    })
}

export!(Component);
