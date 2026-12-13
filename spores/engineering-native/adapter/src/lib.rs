//! Typed `fpl:engineering/native` adapter over the native engineering sidecar.
//!
//! The adapter contains no CAD, tolerance or robotics math. It validates the
//! typed WIT request, forwards one JSON payload through `loam:plugin/ipc`, and
//! maps the response back into the typed result.

wit_bindgen::generate!({
    path: "wit",
    world: "plugin",
    generate_all,
});

use crate::exports::fpl::engineering::native::{
    ArticulationRequest, ArticulationSample, Error, FkRequest, FkResult, GeometryRequest,
    GeometryResult, Guest, IkRequest, IkResult, JointPosition, Limits, Pose, StackupRequest,
    StackupResult,
};
use loam::plugin::ipc;
use serde_json::{Value, json};

struct Component;

impl Guest for Component {
    fn geometry(request: GeometryRequest) -> Result<GeometryResult, Error> {
        let value = send(
            "geometry",
            json!({
                "design-ron": request.design_ron,
                "label": request.label,
                "limits": limits_json(&request.limits),
            }),
        )?;
        Ok(GeometryResult {
            schema: string(&value, "schema")?,
            provider: string(&value, "provider")?,
            design_sha256: string(&value, "design-sha256")?,
            mesh_content_hash: string(&value, "mesh-content-hash")?,
            geometry_json: serialized(&value, "geometry")?,
            scene_json: serialized(&value, "scene")?,
        })
    }

    fn stackup(request: StackupRequest) -> Result<StackupResult, Error> {
        let value = request_call(
            "stackup",
            json!({
                "outer-d-mm": request.outer_d_mm,
                "inner-d-mm": request.inner_d_mm,
                "pitch-mm": request.pitch_mm,
                "tolerance-class": request.tolerance_class,
                "limits": limits_json(&request.limits),
            }),
        )?;
        Ok(StackupResult {
            schema: string(&value, "schema")?,
            provider: string(&value, "provider")?,
            tolerance_class: string(&value, "tolerance-class")?,
            nominal_clearance_mm: number(&value, "nominal-clearance-mm")?,
            worst_clearance_mm: number(&value, "worst-clearance-mm")?,
            worst_mismatch_mm: number(&value, "worst-mismatch-mm")?,
            diameter_tolerance_mm: number(&value, "diameter-tolerance-mm")?,
            pitch_tolerance_mm: number(&value, "pitch-tolerance-mm")?,
            assembles: boolean(&value, "assembles")?,
            margin_mm: number(&value, "margin-mm")?,
        })
    }

    fn forward_kinematics(request: FkRequest) -> Result<FkResult, Error> {
        let value = request_call(
            "forward-kinematics",
            json!({
                "link1-mm": request.link1_mm,
                "link2-mm": request.link2_mm,
                "q1-rad": request.q1_rad,
                "q2-rad": request.q2_rad,
                "limits": limits_json(&request.limits),
            }),
        )?;
        Ok(FkResult {
            schema: string(&value, "schema")?,
            provider: string(&value, "provider")?,
            model: string(&value, "model")?,
            pose: pose(&value)?,
        })
    }


    fn articulation(request: ArticulationRequest) -> Result<Vec<ArticulationSample>, Error> {
        let value = request_call(
            "articulation",
            json!({
                "link1-mm": request.link1_mm,
                "link2-mm": request.link2_mm,
                "q1-start-rad": request.q1_start_rad,
                "q2-start-rad": request.q2_start_rad,
                "q1-end-rad": request.q1_end_rad,
                "q2-end-rad": request.q2_end_rad,
                "count": request.count,
                "limits": limits_json(&request.limits),
            }),
        )?;
        let samples = value.get("samples").and_then(Value::as_array).ok_or(Error::Invalid)?;
        samples.iter().map(|sample| {
            Ok(ArticulationSample {
                u: number(sample, "u")?,
                q1_rad: number(sample, "q1-rad")?,
                q2_rad: number(sample, "q2-rad")?,
                base: joint_position(sample.get("base").ok_or(Error::Invalid)?)?,
                elbow: joint_position(sample.get("elbow").ok_or(Error::Invalid)?)?,
                end: joint_position(sample.get("end").ok_or(Error::Invalid)?)?,
            })
        }).collect()
    }

    fn inverse_kinematics(request: IkRequest) -> Result<IkResult, Error> {
        let target = json!({
            "x-mm": request.target.x_mm,
            "y-mm": request.target.y_mm,
            "z-mm": request.target.z_mm,
            "qw": request.target.qw,
            "qx": request.target.qx,
            "qy": request.target.qy,
            "qz": request.target.qz,
        });
        let value = request_call(
            "inverse-kinematics",
            json!({
                "link1-mm": request.link1_mm,
                "link2-mm": request.link2_mm,
                "target": target,
                "initial-q1-rad": request.initial_q1_rad,
                "initial-q2-rad": request.initial_q2_rad,
                "max-iterations": request.max_iterations,
                "position-tolerance-mm": request.position_tolerance_mm,
                "orientation-tolerance-rad": request.orientation_tolerance_rad,
                "limits": limits_json(&request.limits),
            }),
        )?;
        Ok(IkResult {
            schema: string(&value, "schema")?,
            provider: string(&value, "provider")?,
            model: string(&value, "model")?,
            q1_rad: number(&value, "q1-rad")?,
            q2_rad: number(&value, "q2-rad")?,
            iterations: number(&value, "iterations")? as u32,
            position_error_mm: number(&value, "position-error-mm")?,
            orientation_error_rad: number(&value, "orientation-error-rad")?,
            converged: boolean(&value, "converged")?,
            pose: pose(&value)?,
        })
    }
}

fn limits_json(limits: &Limits) -> Value {
    json!({
        "max-input-bytes": limits.max_input_bytes,
        "max-output-bytes": limits.max_output_bytes,
        "timeout-ms": limits.timeout_ms,
    })
}

fn send(method: &str, payload: Value) -> Result<Value, Error> {
    request_call(method, payload)
}

fn request_call(method: &str, payload: Value) -> Result<Value, Error> {
    let payload = serde_json::to_vec(&payload).map_err(|_| Error::Invalid)?;
    let bytes = ipc::request(method, &payload).map_err(map_error)?;
    let value: Value = serde_json::from_slice(&bytes).map_err(|_| Error::Invalid)?;
    if value.get("typed_error").and_then(Value::as_str) == Some("timeout") {
        return Err(Error::LimitsExceeded);
    }
    Ok(value)
}

fn string(value: &Value, key: &str) -> Result<String, Error> {
    value
        .get(key)
        .and_then(Value::as_str)
        .map(str::to_owned)
        .ok_or(Error::Invalid)
}

fn number(value: &Value, key: &str) -> Result<f64, Error> {
    value.get(key).and_then(Value::as_f64).ok_or(Error::Invalid)
}

fn boolean(value: &Value, key: &str) -> Result<bool, Error> {
    value.get(key).and_then(Value::as_bool).ok_or(Error::Invalid)
}

fn serialized(value: &Value, key: &str) -> Result<String, Error> {
    let nested = value.get(key).ok_or(Error::Invalid)?;
    serde_json::to_string(nested).map_err(|_| Error::Invalid)
}

fn pose(value: &Value) -> Result<Pose, Error> {
    let pose = value.get("pose").ok_or(Error::Invalid)?;
    Ok(Pose {
        x_mm: number(pose, "x-mm")?,
        y_mm: number(pose, "y-mm")?,
        z_mm: number(pose, "z-mm")?,
        qw: number(pose, "qw")?,
        qx: number(pose, "qx")?,
        qy: number(pose, "qy")?,
        qz: number(pose, "qz")?,
    })
}

fn joint_position(value: &Value) -> Result<JointPosition, Error> {
    Ok(JointPosition {
        x_mm: number(value, "x-mm")?,
        y_mm: number(value, "y-mm")?,
        z_mm: number(value, "z-mm")?,
    })
}

fn map_error(error: ipc::Error) -> Error {
    match error {
        ipc::Error::Denied => Error::Denied,
        ipc::Error::Unavailable => Error::Unavailable,
        ipc::Error::Invalid => Error::Invalid,
        ipc::Error::Io => Error::Io,
    }
}

export!(Component);
