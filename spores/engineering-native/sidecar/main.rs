//! Native sidecar for the bounded `fpl:engineering/native` plugin.
//!
//! The sidecar owns no engineering math. It calls the existing canonical
//! crates:
//!
//! * `transmog-kernel` / `transmog-dfm` for a single-body DesignDocument,
//!   exact-or-tessellated properties, DFM findings, and a ray wall-thickness
//!   field;
//! * `transmog-dfm::mating` + `transmog-draft::iso` for an ISO 2768-1
//!   dimensional stack-up;
//! * `black_book::kinematics` / `black_book::ik` for a planar two-link arm.
//!
//! One request object per line, one response object per line. This is the
//! canonical `loam:plugin/ipc@0.1.0` wire shape; it is not a network service.

use std::io::{self, BufRead, Write};

use black_book::attitude::Quaternion;
use black_book::ik::{solve_ik, solution_pose, IkOptions};
use black_book::kinematics::{forward_kinematics, KinematicModel};
use black_book::linalg::Vector;
use black_book::transform::Transform3;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use transmog_core::design::DesignDocument;
use transmog_core::interface_value::FrameId;
use transmog_draft::iso::ToleranceClass;

const MAX_INPUT_BYTES: usize = 1_048_576;
const PROVIDER_TRANSFORM: &str = "transmog-kernel@0.1.1-drafting + transmog-dfm@0.1.1-drafting + black_book@f5a7c0b34635a48f29b70adad205995ca0f54dd2";
const PROVIDER_STACKUP: &str =
    "transmog-dfm::mating::stackup@0.1.1-drafting + transmog-draft ISO 2768-1:1989";
const PROVIDER_ROBOTICS: &str = "black_book@f5a7c0b34635a48f29b70adad205995ca0f54dd2";

fn main() -> io::Result<()> {
    let stdin = io::stdin();
    let mut stdout = io::stdout().lock();
    for line in stdin.lock().lines() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let response = match serde_json::from_str::<Value>(&line) {
            Ok(request) => dispatch(&request),
            Err(_) => json!({"ok": false, "error": "invalid"}),
        };
        serde_json::to_writer(&mut stdout, &response)?;
        stdout.write_all(b"\n")?;
        stdout.flush()?;
    }
    Ok(())
}

fn dispatch(request: &Value) -> Value {
    let method = request.get("method").and_then(Value::as_str).unwrap_or("");
    let payload = request.get("payload").unwrap_or(&Value::Null);
    let result = match method {
        "geometry" => geometry(payload),
        "stackup" => stackup(payload),
        "forward-kinematics" => forward_kinematics_call(payload),
        "inverse-kinematics" => inverse_kinematics(payload),
        "articulation" => articulation(payload),
        "" => Err("invalid".to_string()),
        _ => Err("invalid".to_string()),
    };
    match result {
        Ok(value) => json!({"ok": true, "payload": value}),
        Err(error) => json!({"ok": false, "error": error}),
    }
}

fn fail(reason: &str) -> String {
    match reason {
        "denied" => "denied".into(),
        "invalid" => "invalid".into(),
        "unsupported" => "unsupported".into(),
        "limits-exceeded" => "limits-exceeded".into(),
        "io" => "io".into(),
        _ => "unavailable".into(),
    }
}

fn number(payload: &Value, key: &str) -> Result<f64, String> {
    let value = payload
        .get(key)
        .and_then(Value::as_f64)
        .ok_or_else(|| fail("invalid"))?;
    if value.is_finite() {
        Ok(value)
    } else {
        Err(fail("invalid"))
    }
}

fn text<'a>(payload: &'a Value, key: &str) -> Result<&'a str, String> {
    payload
        .get(key)
        .and_then(Value::as_str)
        .ok_or_else(|| fail("invalid"))
}

fn check_limits(payload: &Value, bytes: usize) -> Result<(), String> {
    let max = payload
        .get("limits")
        .and_then(|limits| limits.get("max-input-bytes"))
        .and_then(Value::as_u64)
        .unwrap_or(MAX_INPUT_BYTES as u64) as usize;
    if bytes > max.min(MAX_INPUT_BYTES) {
        return Err(fail("limits-exceeded"));
    }
    Ok(())
}

fn geometry(payload: &Value) -> Result<Value, String> {
    let design_ron = text(payload, "design-ron")?;
    check_limits(payload, design_ron.len())?;
    let label = payload
        .get("label")
        .and_then(Value::as_str)
        .unwrap_or("design");

    let doc = DesignDocument::from_ron(design_ron).map_err(|_| fail("invalid"))?;
    doc.validate().map_err(|_| fail("invalid"))?;
    let placed = transmog_kernel::assembly::assemble(&doc).map_err(|_| fail("unsupported"))?;
    if placed.len() != 1 {
        // v1 is deliberately a single-part report. A multi-body design needs a
        // separate bounded DFM/report contract rather than silently analysing
        // only the first body.
        return Err(fail("unsupported"));
    }
    let solid = &placed[0].solid;
    let mesh = solid.mesh.clone();

    let props = solid
        .geometric_properties(FrameId("design".into()))
        .map_err(|_| fail("invalid"))?;
    let mesh_mp = mesh.mass_properties().ok_or_else(|| fail("invalid"))?;
    let aabb = mesh.aabb().ok_or_else(|| fail("invalid"))?;
    let volume = props.volume.0;
    let material = black_book::materials::Material::Al6061;
    let density = black_book::materials::density_kg_per_m3(material);
    let mass = black_book::materials::mass_kg(material, volume);

    let rec = transmog_pipeline::rollback::recognize(
        &mesh,
        &transmog_pipeline::rollback::RollbackParams::default(),
    );
    let view = transmog_pipeline::manufacturing::ManufacturingView::from_recovered(&mesh, &rec);
    let tools = transmog_dfm::ToolingProfile::taig_default();
    let profiles = transmog_dfm::ProcessProfiles::mtk_2026_6_0_without_turning();
    let findings = transmog_dfm::analyse_process_with_view(&rec, &view, &tools, &profiles);

    let wall = transmog_dfm::wall::analyse(
        &mesh,
        &transmog_dfm::wall::WallThicknessParams {
            method: transmog_dfm::wall::WallMethod::Ray,
            resolution: 500,
            tolerance_mm: 0.0,
        },
    );

    let mut sums = vec![0.0f64; mesh.positions.len()];
    let mut counts = vec![0u32; mesh.positions.len()];
    let mut valid_triangles = 0usize;
    for (i, sample) in wall.per_triangle_mm.iter().enumerate() {
        if let Some(thickness) = sample {
            if !thickness.is_finite() {
                continue;
            }
            valid_triangles += 1;
            let t = mesh.triangles[i];
            for v in t {
                sums[v as usize] += *thickness;
                counts[v as usize] += 1;
            }
        }
    }
    let measured: Vec<f64> = sums
        .iter()
        .zip(&counts)
        .filter(|(_, c)| **c > 0)
        .map(|(s, c)| s / f64::from(*c))
        .collect();
    let field_min = measured.iter().copied().fold(f64::INFINITY, f64::min);
    let field_max = measured
        .iter()
        .copied()
        .fold(f64::NEG_INFINITY, f64::max);
    let field_mean = if measured.is_empty() {
        0.0
    } else {
        measured.iter().sum::<f64>() / measured.len() as f64
    };
    let values: Vec<f32> = sums
        .iter()
        .zip(&counts)
        .map(|(s, c)| {
            if *c > 0 {
                (*s / f64::from(*c)) as f32
            } else {
                field_mean as f32
            }
        })
        .collect();
    let missing_vertices = counts.iter().filter(|c| **c == 0).count();

    let positions: Vec<f32> = mesh
        .positions
        .iter()
        .flat_map(|p| [p.x as f32, p.y as f32, p.z as f32])
        .collect();
    let indices: Vec<u32> = mesh.triangles.iter().flat_map(|t| t.iter().copied()).collect();

    let feature_records: Vec<Value> = rec
        .steps
        .iter()
        .enumerate()
        .map(|(index, step)| {
            let surfaces: Vec<Value> = step
                .surfaces
                .iter()
                .map(|surface| {
                    json!({
                        "face": surface.face,
                        "patch": surface.patch,
                        "role": surface.role.as_str(),
                        "kind": surface.kind,
                        "radius_mm": surface.radius_mm,
                        "centroid_mm": [surface.centroid.x, surface.centroid.y, surface.centroid.z],
                        "normal": [surface.normal.x, surface.normal.y, surface.normal.z],
                        "area_mm2": surface.area_mm2
                    })
                })
                .collect();
            json!({
                "index": index,
                "id": format!("feature-{index}"),
                "kind": step.feature.name(),
                "summary": step.feature.summary(),
                "additive": step.additive,
                "placement": {
                    "origin_mm": [step.placement.origin.x, step.placement.origin.y, step.placement.origin.z],
                    "axis": [step.placement.axis.x, step.placement.axis.y, step.placement.axis.z],
                    "ref_dir": [step.placement.ref_dir.x, step.placement.ref_dir.y, step.placement.ref_dir.z]
                },
                "surfaces": surfaces,
                "source_geometry_keys": step.source_geometry_keys
            })
        })
        .collect();

    let findings_json: Vec<Value> = findings
        .iter()
        .map(|f| {
            let family = transmog_dfm::rule_family(f.rule.as_str())
                .map(|family| format!("{family:?}").to_lowercase());
            json!({
                "rule": f.rule,
                "family": family,
                "severity": format!("{:?}", f.severity).to_lowercase(),
                "feature": f.feature,
                "feature_id": f.feature.map(|index| format!("feature-{index}")),
                "measured": f.measured,
                "limit": f.limit,
                "units": f.units,
                "basis": match f.basis {
                    transmog_dfm::Basis::Geometric => json!({"kind":"geometric"}),
                    transmog_dfm::Basis::Published { source } => json!({"kind":"published","source":source}),
                    transmog_dfm::Basis::Practice { note } => json!({"kind":"practice","note":note})
                },
                "hard": f.basis.is_hard(),
                "assumption": f.assumption,
                "message": f.message
            })
        })
        .collect();

    let input_sha = format!("{:x}", Sha256::digest(design_ron.as_bytes()));
    let mesh_hash = mesh.content_hash();
    let geometry = json!({
        "schema": "transmog.engineering.geometry.v1",
        "label": label,
        "source": {
            "design": format!("inline DesignDocument ({label})"),
            "design_sha256": input_sha,
            "mesh_content_hash": mesh_hash,
            "software": "transmog-kernel 0.1.1-drafting",
            "units": "mm"
        },
        "assembly": {
            "placed_parts": placed.len(),
            "part_id": placed[0].id.0,
            "body_id": placed[0].body.0,
            "name": placed[0].name,
            "note": "v1 reports one placed body; multi-body documents are refused rather than partially analysed"
        },
        "geometry": {
            "vertices": mesh.positions.len(),
            "triangles": mesh.triangles.len(),
            "bbox_mm": {
                "min": [aabb.min.x, aabb.min.y, aabb.min.z],
                "max": [aabb.max.x, aabb.max.y, aabb.max.z],
                "size": [aabb.max.x-aabb.min.x, aabb.max.y-aabb.min.y, aabb.max.z-aabb.min.z]
            },
            "volume_mm3": volume,
            "surface_area_mm2": mesh_mp.surface_area,
            "centroid_mm": [props.centroid.coordinates[0].magnitude(), props.centroid.coordinates[1].magnitude(), props.centroid.coordinates[2].magnitude()],
            "volume_inertia_mm5": props.centroidal_inertia,
            "property_fidelity": format!("{:?}", props.fidelity)
        },
        "material": {
            "name": "Al6061",
            "density_kg_m3": density,
            "density_source": "black_book::materials (MatWeb/ASM datasheet transcription)",
            "mass_kg": mass,
            "note": "mass is rho*V from the exact-or-tessellated volume; it is not a weigh-in"
        },
        "features": feature_records,
        "dfm": {
            "schema": "transmog.dfm.report.v1",
            "tooling": tools.name,
            "process_profile": "MTK 2026.6.0 compatibility profile, vendor defaults not a standard",
            "machine": null,
            "machine_rules_ran": false,
            "features": rec.steps.len(),
            "findings": findings_json,
            "analysis": {
                "engine": "transmog_dfm::analyse_process_with_view",
                "tooling": tools.name,
                "process_profile": "MTK 2026.6.0 compatibility profile, vendor defaults not a standard",
                "families_present": findings_json.iter().filter_map(|f| f.get("family").and_then(|v| v.as_str())).collect::<std::collections::BTreeSet<_>>(),
                "note": "core geometric/practice rules plus drilling, milling and turning process passes; machine-dependent tool-holding rules did not run because no machine was named"
            },
            "summary": {
                "total": findings.len(),
                "blockers": findings.iter().filter(|f| matches!(f.severity, transmog_dfm::Severity::Blocker)).count(),
                "warnings": findings.iter().filter(|f| matches!(f.severity, transmog_dfm::Severity::Warning)).count(),
                "notes": findings.iter().filter(|f| matches!(f.severity, transmog_dfm::Severity::Note)).count()
            },
            "verdict": if findings.iter().any(|f| matches!(f.severity, transmog_dfm::Severity::Blocker)) { "blocked" } else { "makeable" }
        },
        "wall_thickness": {
            "method": "ray (both directions, nearest exit)",
            "source": "transmog-dfm::wall::analyse",
            "triangles_measured": valid_triangles,
            "triangles_total": mesh.triangles.len(),
            "vertices_without_sample": missing_vertices,
            "min_mm": if wall.min.is_some() { Value::from(wall.min.as_ref().unwrap().thickness_mm) } else { Value::Null },
            "max_mm": if wall.max.is_some() { Value::from(wall.max.as_ref().unwrap().thickness_mm) } else { Value::Null },
            "sample_count": wall.samples.len()
        },
        "not_claimed": [
            "no FEA solve",
            "no CFD solve",
            "no CAM toolpath generation",
            "no manufacturing release",
            "no weapon, targeting or terminal-effects workflow"
        ]
    });

    let scene = json!({
        "schema": "soil.mesh3d.scene.v1",
        "provider": "transmog-kernel@0.1.1-drafting",
        "title": "Transmog engineering mesh and wall field",
        "subtitle": label,
        "source": "Transmog DesignDocument -> tessellation kernel -> transmog-dfm wall ray field",
        "units": {"x":"mm","y":"mm","z":"mm","value":"mm"},
        "parameters": {"label": label},
        "parameters-schema": [],
        "camera": {"yaw":0.72,"pitch":0.32,"distance":1.85,"zoom":1.0,"fov_deg":42},
        "bounds": {
            "x":[aabb.min.x,aabb.max.x],
            "y":[aabb.min.y,aabb.max.y],
            "z":[aabb.min.z,aabb.max.z]
        },
        "features": feature_records.clone(),
        "markers": feature_records.iter().enumerate().map(|(i, feature)| {
            let origin = feature["placement"]["origin_mm"].clone();
            let colors = ["#2f6fed","#d97706","#0f766e","#7c3aed","#be123c","#0891b2"];
            json!({
                "id": feature["id"],
                "feature": feature["index"],
                "label": format!("{} · {}", feature["kind"].as_str().unwrap_or("feature"), feature["summary"].as_str().unwrap_or("")),
                "position": origin,
                "color": colors[i % colors.len()],
                "surfaces": feature["surfaces"].clone()
            })
        }).collect::<Vec<_>>(),
        "mesh": {
            "vertex-count": mesh.positions.len(),
            "triangle-count": mesh.triangles.len(),
            "positions-base64": base64_f32(&positions),
            "indices-base64": base64_u32(&indices),
            "positions-encoding": "f32le-base64",
            "indices-encoding": "u32le-base64"
        },
        "fields": [{
            "id":"wall_thickness",
            "label":"ray wall thickness",
            "unit":"mm",
            "values-base64": base64_f32(&values),
            "encoding":"f32le-base64",
            "min":field_min,
            "max":field_max,
            "mean":field_mean,
            "method":"ray-cast both directions to nearest exit",
            "source":"transmog-dfm::wall::analyse",
            "approximation":false,
            "note":"measured on the tessellated closed boundary; not a solver field"
        }],
        "provenance": {
            "schema":"soil.mesh3d.provenance.v1",
            "design_sha256": format!("{:x}", Sha256::digest(design_ron.as_bytes())),
            "mesh_content_hash": mesh_hash,
            "geometry_schema":"transmog.engineering.geometry.v1",
            "dfm_schema":"transmog.dfm.report.v1"
        }
    });

    Ok(json!({
        "schema": "fpl.engineering.geometry-outcome.v1",
        "provider": PROVIDER_TRANSFORM,
        "design-sha256": input_sha,
        "mesh-content-hash": mesh_hash,
        "geometry": geometry,
        "scene": scene,
    }))
}

fn stackup(payload: &Value) -> Result<Value, String> {
    let outer_d = number(payload, "outer-d-mm")?;
    let inner_d = number(payload, "inner-d-mm")?;
    let pitch = payload
        .get("pitch-mm")
        .and_then(Value::as_f64)
        .map(|value| if value.is_finite() { Ok(value) } else { Err(fail("invalid")) })
        .transpose()?;
    let class_text = text(payload, "tolerance-class")?.to_ascii_lowercase();
    let class = match class_text.as_str() {
        "f" => ToleranceClass::F,
        "m" => ToleranceClass::M,
        "c" => ToleranceClass::C,
        "v" => ToleranceClass::V,
        _ => return Err(fail("invalid")),
    };
    let fit = transmog_dfm::mating::MatingFit {
        label: "provider stack-up".into(),
        outer_d,
        inner_d,
        pitch,
    };
    let Some(result) = transmog_dfm::mating::stackup(&fit, class) else {
        return Err(fail("unsupported"));
    };
    Ok(json!({
        "schema": "transmog.dfm.stackup.v1",
        "provider": PROVIDER_STACKUP,
        "tolerance-class": class.designation(),
        "nominal-clearance-mm": fit.nominal_clearance(),
        "worst-clearance-mm": result.worst_clearance,
        "worst-mismatch-mm": result.worst_mismatch,
        "diameter-tolerance-mm": result.diameter_tol,
        "pitch-tolerance-mm": result.pitch_tol,
        "assembles": result.assembles(),
        "margin-mm": result.margin(),
        "basis": "ISO 2768-1:1989 Table 1, as encoded by transmog-draft::iso",
        "assumptions": "diameters are the hole and pin; pitch tolerance applies twice when both parts locate the same joint"
    }))
}

struct Planar2Link {
    link1_m: f64,
    link2_m: f64,
}

impl KinematicModel<2> for Planar2Link {
    fn screw_axis(&self, joint: usize) -> Vector<6> {
        match joint {
            0 => Vector::new([0.0, 0.0, 1.0, 0.0, 0.0, 0.0]),
            _ => Vector::new([0.0, 0.0, 1.0, 0.0, -self.link1_m, 0.0]),
        }
    }

    fn home_transform(&self) -> Transform3 {
        Transform3::new(
            Quaternion::IDENTITY,
            Vector::new([self.link1_m + self.link2_m, 0.0, 0.0]),
        )
        .expect("finite positive link lengths")
    }
}

fn pose_json(pose: Transform3) -> Value {
    json!({
        "x-mm": pose.translation_m.get(0) * 1000.0,
        "y-mm": pose.translation_m.get(1) * 1000.0,
        "z-mm": pose.translation_m.get(2) * 1000.0,
        "qw": pose.rotation.w,
        "qx": pose.rotation.x,
        "qy": pose.rotation.y,
        "qz": pose.rotation.z
    })
}

fn forward_kinematics_call(payload: &Value) -> Result<Value, String> {
    let link1_mm = number(payload, "link1-mm")?;
    let link2_mm = number(payload, "link2-mm")?;
    let q1 = number(payload, "q1-rad")?;
    let q2 = number(payload, "q2-rad")?;
    if link1_mm <= 0.0 || link2_mm <= 0.0 {
        return Err(fail("invalid"));
    }
    let model = Planar2Link {
        link1_m: link1_mm / 1000.0,
        link2_m: link2_mm / 1000.0,
    };
    let pose = forward_kinematics(&model, &[q1, q2]).map_err(|_| fail("invalid"))?;
    Ok(json!({
        "schema": "black_book.robotics.fk.v1",
        "provider": PROVIDER_ROBOTICS,
        "model": "planar-2r (revolute z, link lengths in mm at input; SE(3) math in m)",
        "pose": pose_json(pose)
    }))
}

fn inverse_kinematics(payload: &Value) -> Result<Value, String> {
    let link1_mm = number(payload, "link1-mm")?;
    let link2_mm = number(payload, "link2-mm")?;
    if link1_mm <= 0.0 || link2_mm <= 0.0 {
        return Err(fail("invalid"));
    }
    let target = payload
        .get("target")
        .ok_or_else(|| fail("invalid"))?;
    let x_m = number(target, "x-mm")? / 1000.0;
    let y_m = number(target, "y-mm")? / 1000.0;
    let z_m = number(target, "z-mm")? / 1000.0;
    let qw = number(target, "qw")?;
    let qx = number(target, "qx")?;
    let qy = number(target, "qy")?;
    let qz = number(target, "qz")?;
    let quaternion = Quaternion::new(qw, qx, qy, qz)
        .and_then(|q| q.normalize())
        .map_err(|_| fail("invalid"))?;
    let target_pose = Transform3::new(quaternion, Vector::new([x_m, y_m, z_m]))
        .map_err(|_| fail("invalid"))?;
    let initial = [number(payload, "initial-q1-rad")?, number(payload, "initial-q2-rad")?];
    let mut options = IkOptions::default();
    if let Some(iterations) = payload.get("max-iterations").and_then(Value::as_u64) {
        options.max_iterations = iterations.clamp(1, 10_000) as u32;
    }
    if let Some(tolerance) = payload.get("position-tolerance-mm").and_then(Value::as_f64) {
        options.position_tolerance_m = (tolerance / 1000.0).max(f64::MIN_POSITIVE);
    }
    if let Some(tolerance) = payload.get("orientation-tolerance-rad").and_then(Value::as_f64) {
        options.orientation_tolerance_rad = tolerance.max(f64::MIN_POSITIVE);
    }
    let model = Planar2Link {
        link1_m: link1_mm / 1000.0,
        link2_m: link2_mm / 1000.0,
    };
    let solution = solve_ik(&model, &initial, target_pose, None, &options)
        .map_err(|_| fail("invalid"))?;
    let pose = solution_pose(&model, &solution).map_err(|_| fail("invalid"))?;
    Ok(json!({
        "schema": "black_book.robotics.ik.v1",
        "provider": PROVIDER_ROBOTICS,
        "model": "planar-2r (revolute z, link lengths in mm at input; SE(3) math in m)",
        "q1-rad": solution.joints[0],
        "q2-rad": solution.joints[1],
        "iterations": solution.iterations,
        "position-error-mm": solution.position_error_m * 1000.0,
        "orientation-error-rad": solution.orientation_error_rad,
        "converged": solution.converged,
        "pose": pose_json(pose)
    }))
}

struct Planar1Link {
    link1_m: f64,
}

impl KinematicModel<1> for Planar1Link {
    fn screw_axis(&self, _joint: usize) -> Vector<6> {
        Vector::new([0.0, 0.0, 1.0, 0.0, 0.0, 0.0])
    }

    fn home_transform(&self) -> Transform3 {
        Transform3::new(Quaternion::IDENTITY, Vector::new([self.link1_m, 0.0, 0.0]))
            .expect("finite positive link length")
    }
}

fn joint_json(pose: Transform3) -> Value {
    json!({
        "x-mm": pose.translation_m.get(0) * 1000.0,
        "y-mm": pose.translation_m.get(1) * 1000.0,
        "z-mm": pose.translation_m.get(2) * 1000.0
    })
}

fn articulation(payload: &Value) -> Result<Value, String> {
    let link1_mm = number(payload, "link1-mm")?;
    let link2_mm = number(payload, "link2-mm")?;
    if link1_mm <= 0.0 || link2_mm <= 0.0 {
        return Err(fail("invalid"));
    }
    let q1_start = number(payload, "q1-start-rad")?;
    let q2_start = number(payload, "q2-start-rad")?;
    let q1_end = number(payload, "q1-end-rad")?;
    let q2_end = number(payload, "q2-end-rad")?;
    let count = payload
        .get("count")
        .and_then(Value::as_u64)
        .unwrap_or(32)
        .clamp(2, 500) as usize;
    let link1 = Planar1Link { link1_m: link1_mm / 1000.0 };
    let arm = Planar2Link { link1_m: link1_mm / 1000.0, link2_m: link2_mm / 1000.0 };
    let mut samples = Vec::with_capacity(count);
    for index in 0..count {
        let u = index as f64 / (count - 1) as f64;
        let q1 = q1_start + (q1_end - q1_start) * u;
        let q2 = q2_start + (q2_end - q2_start) * u;
        let elbow = forward_kinematics(&link1, &[q1]).map_err(|_| fail("invalid"))?;
        let end = forward_kinematics(&arm, &[q1, q2]).map_err(|_| fail("invalid"))?;
        samples.push(json!({
            "u": u,
            "q1-rad": q1,
            "q2-rad": q2,
            "base": {"x-mm": 0.0, "y-mm": 0.0, "z-mm": 0.0},
            "elbow": joint_json(elbow),
            "end": joint_json(end)
        }));
    }
    Ok(json!({
        "schema": "black_book.robotics.articulation.v1",
        "provider": PROVIDER_ROBOTICS,
        "model": "planar-2r articulated links; FK from black_book::kinematics",
        "samples": samples
    }))
}

fn base64_f32(values: &[f32]) -> String {
    let mut bytes = Vec::with_capacity(values.len() * 4);
    for value in values {
        bytes.extend_from_slice(&value.to_le_bytes());
    }
    base64(&bytes)
}

fn base64_u32(values: &[u32]) -> String {
    let mut bytes = Vec::with_capacity(values.len() * 4);
    for value in values {
        bytes.extend_from_slice(&value.to_le_bytes());
    }
    base64(&bytes)
}

fn base64(bytes: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity((bytes.len() + 2) / 3 * 4);
    for chunk in bytes.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = (u32::from(b[0]) << 16) | (u32::from(b[1]) << 8) | u32::from(b[2]);
        out.push(T[((n >> 18) & 63) as usize] as char);
        out.push(T[((n >> 12) & 63) as usize] as char);
        out.push(if chunk.len() > 1 {
            T[((n >> 6) & 63) as usize] as char
        } else {
            '='
        });
        out.push(if chunk.len() > 2 {
            T[(n & 63) as usize] as char
        } else {
            '='
        });
    }
    out
}
