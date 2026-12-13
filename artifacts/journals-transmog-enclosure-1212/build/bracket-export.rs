//! Bounded export of one authored Transmog design for Journals engineering work.
//!
//! Emits real geometry, exact-or-tessellated geometric properties, a DFM report
//! from the existing transmog-dfm rules, a ray wall-thickness field, and a typed
//! `soil.mesh3d.scene.v1` view. It does not solve FEA/CFD, invent a result, or
//! reimplement a CAD kernel.

use std::fs;
use std::path::{Path, PathBuf};

use anyhow::{Context as _, Result};
use black_book::materials::{self, Material};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use transmog_core::design::DesignDocument;
use transmog_core::interface_value::FrameId;

fn main() -> Result<()> {
    let mut args = std::env::args().skip(1);
    let input = PathBuf::from(args.next().context("usage: bracket-export DESIGN.ron OUTDIR LABEL")?);
    let outdir = PathBuf::from(args.next().context("missing output directory")?);
    let label = args.next().unwrap_or_else(|| "bracket".to_string());
    fs::create_dir_all(&outdir).with_context(|| format!("creating {}", outdir.display()))?;

    let ron = fs::read_to_string(&input).with_context(|| format!("reading {}", input.display()))?;
    let doc = DesignDocument::from_ron(&ron)
        .with_context(|| format!("{} is not a DesignDocument", input.display()))?;
    doc.validate()
        .with_context(|| format!("{} is not a valid design", input.display()))?;

    let placed = transmog_kernel::assembly::assemble(&doc).context("building design")?;
    if placed.len() != 1 {
        anyhow::bail!("expected one body, got {}; v1 is a single-part export", placed.len());
    }
    let solid = &placed[0].solid;
    let mesh = solid.mesh.clone();

    // Write the actual triangle boundary as binary STL.
    let stl = outdir.join("bracket.stl");
    transmog_ingest::mesh_io::write_stl(&mesh, &stl)
        .with_context(|| format!("writing {}", stl.display()))?;

    let props = solid
        .geometric_properties(FrameId("design".into()))
        .context("geometric properties")?;
    let mesh_mp = mesh.mass_properties().context("mesh mass properties")?;
    let aabb = mesh.aabb().context("mesh has no bounds")?;
    let volume = props.volume.0;
    let material = Material::Al6061;
    let density = materials::density_kg_per_m3(material);
    let mass = materials::mass_kg(material, volume);

    // Existing DFM rules over the existing recovery path, exactly as the `dfm`
    // command does for a mesh input.
    let rec = transmog_pipeline::rollback::recognize(
        &mesh,
        &transmog_pipeline::rollback::RollbackParams::default(),
    );
    let view = transmog_pipeline::manufacturing::ManufacturingView::from_recovered(&mesh, &rec);
    let tools = transmog_dfm::ToolingProfile::taig_default();
    let profiles = transmog_dfm::ProcessProfiles::mtk_2026_6_0_without_turning();
    let findings = transmog_dfm::analyse_process_with_view(&rec, &view, &tools, &profiles);

    // Existing wall-thickness owner: per-triangle ray thickness both ways.
    let wall = transmog_dfm::wall::analyse(
        &mesh,
        &transmog_dfm::wall::WallThicknessParams {
            method: transmog_dfm::wall::WallMethod::Ray,
            resolution: 500,
            tolerance_mm: 0.0,
        },
    );

    // Per-vertex field from the per-triangle ray samples. Missing triangles stay
    // missing in the receipt; for rendering they take the measured mean.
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
    let field_max = measured.iter().copied().fold(f64::NEG_INFINITY, f64::max);
    let field_mean = if measured.is_empty() { 0.0 } else { measured.iter().sum::<f64>() / measured.len() as f64 };
    let values: Vec<f32> = sums
        .iter()
        .zip(&counts)
        .map(|(s, c)| if *c > 0 { (*s / f64::from(*c)) as f32 } else { field_mean as f32 })
        .collect();
    let missing_vertices = counts.iter().filter(|c| **c == 0).count();

    let positions: Vec<f32> = mesh.positions.iter().flat_map(|p| [p.x as f32, p.y as f32, p.z as f32]).collect();
    let indices: Vec<u32> = mesh.triangles.iter().flat_map(|t| t.iter().copied()).collect();

    // The recovered feature tree, including the exact surface patches each
    // semantic feature was built from. These are Transmog's own handles, not a
    // new provider interface; the scene only carries them for presentation.
    let feature_records: Vec<Value> = rec.steps.iter().enumerate().map(|(index, step)| {
        let surfaces: Vec<Value> = step.surfaces.iter().map(|surface| json!({
            "face": surface.face,
            "patch": surface.patch,
            "role": surface.role.as_str(),
            "kind": surface.kind,
            "radius_mm": surface.radius_mm,
            "centroid_mm": [surface.centroid.x, surface.centroid.y, surface.centroid.z],
            "normal": [surface.normal.x, surface.normal.y, surface.normal.z],
            "area_mm2": surface.area_mm2
        })).collect();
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
    }).collect();

    let findings_json: Vec<Value> = findings.iter().map(|f| {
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
    }).collect();

    let input_sha = format!("{:x}", Sha256::digest(ron.as_bytes()));
    let mesh_hash = mesh.content_hash();
    let geometry = json!({
        "schema": "transmog.engineering.geometry.v1",
        "label": label,
        "source": {
            "design": input.display().to_string(),
            "design_sha256": input_sha,
            "mesh_content_hash": mesh_hash,
            "software": format!("transmog-kernel {}", env!("CARGO_PKG_VERSION")),
            "units": "mm"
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
        "features": feature_records.clone(),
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
            "no toolpath generation",
            "no manufacturing release"
        ]
    });
    fs::write(outdir.join("geometry.json"), serde_json::to_vec_pretty(&geometry)?)?;

    let scene = json!({
        "schema": "soil.mesh3d.scene.v1",
        "provider": "transmog-kernel@0.1.1-drafting",
        "title": "Bracket · Transmog mesh and wall field",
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
            "design_sha256": format!("{:x}", Sha256::digest(ron.as_bytes())),
            "mesh_content_hash": mesh_hash,
            "geometry_schema":"transmog.engineering.geometry.v1",
            "dfm_schema":"transmog.dfm.report.v1"
        }
    });
    fs::write(outdir.join("scene.json"), serde_json::to_vec_pretty(&scene)?)?;
    fs::write(outdir.join("dfm.json"), serde_json::to_vec_pretty(&geometry["dfm"])?)?;

    println!("{}", serde_json::to_string_pretty(&json!({
        "outdir": outdir.display().to_string(),
        "volume_mm3": volume,
        "mass_kg": mass,
        "mesh": {"vertices": mesh.positions.len(), "triangles": mesh.triangles.len()},
        "dfm": geometry["dfm"]["summary"],
        "wall_mm": {"min": geometry["wall_thickness"]["min_mm"], "max": geometry["wall_thickness"]["max_mm"]}
    }))?);
    Ok(())
}

fn base64_f32(values: &[f32]) -> String {
    let mut bytes = Vec::with_capacity(values.len()*4);
    for v in values { bytes.extend_from_slice(&v.to_le_bytes()); }
    base64(&bytes)
}
fn base64_u32(values: &[u32]) -> String {
    let mut bytes = Vec::with_capacity(values.len()*4);
    for v in values { bytes.extend_from_slice(&v.to_le_bytes()); }
    base64(&bytes)
}
fn base64(bytes: &[u8]) -> String {
    const T: &[u8;64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity((bytes.len()+2)/3*4);
    for chunk in bytes.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = (u32::from(b[0])<<16) | (u32::from(b[1])<<8) | u32::from(b[2]);
        out.push(T[((n>>18)&63) as usize] as char);
        out.push(T[((n>>12)&63) as usize] as char);
        out.push(if chunk.len()>1 { T[((n>>6)&63) as usize] as char } else { '=' });
        out.push(if chunk.len()>2 { T[(n&63) as usize] as char } else { '=' });
    }
    out
}
