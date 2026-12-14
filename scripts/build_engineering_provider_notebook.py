#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Build the provider-backed EngineeringProviderLab notebook."""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "integrations/jupyter/journals/EngineeringProviderLab.ipynb"


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip().splitlines(True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": text.strip().splitlines(True)}


cells = [
    md("""
# Transmog + Black Book · provider-backed engineering lab

This notebook calls the installed Loam plugin `fpl.engineering.native`
(`fpl:engineering/native@0.1.0`). The plugin's Wasm adapter talks to a native
sidecar over the canonical `loam:plugin/ipc@0.1.0` boundary. The sidecar links
the actual owner crates:

| Domain | Owner | Revision |
|---|---|---|
| Parametric geometry, assembly, exact properties, DFM, wall field | `transmog-kernel` / `transmog-dfm` | source export `0.1.1-drafting` |
| Dimensional stack-up / ISO 2768-1 | `transmog-dfm::mating`, `transmog-draft` | source export `0.1.1-drafting` |
| Planar two-link FK / IK | `black_book` | `f5a7c0b34635a48f29b70adad205995ca0f54dd2` |

The notebook contains no CAD, tolerance or robotics algorithm. Python only
calls the provider, validates its emitted numbers against independent arithmetic
or the provider's own pose residual, and presents the result. **Civil
engineering only**: no weapon, targeting, terminal-effects or weapon-
manufacturing workflow is exposed or exercised.

Cached Tend package: `journals-transmog@0.2.0`. The live provider path is
separate from the cached-output reader helpers so a missing provider fails
closed rather than silently reusing a poster.
"""),
    code("""
import json, math, os, pathlib, shutil, subprocess, sys
from IPython.display import HTML, display, Image, Markdown

ROOT = pathlib.Path(os.environ.get("JOURNALS_ROOT", "/home/ajmwagar/work/journals-transmog-provider-1213")).resolve()
OUT = pathlib.Path(os.environ.get("ENGINEERING_OUT", pathlib.Path.cwd())).resolve()
OUT.mkdir(parents=True, exist_ok=True)
LOAM = os.environ.get("ENGINEERING_LOAM") or shutil.which("loam") or "/usr/local/bin/loam"
COMMAND_ROOT = os.environ.get("ENGINEERING_COMMAND_ROOT", str(ROOT / ".scratch/engineering-provider/commands"))
SPORE_ROOT = os.environ.get("ENGINEERING_SPORE_ROOT", str(ROOT / ".scratch/engineering-provider/spores"))
TIMEOUT = float(os.environ.get("ENGINEERING_TIMEOUT", "180"))
assert pathlib.Path(COMMAND_ROOT).is_dir(), COMMAND_ROOT
assert pathlib.Path(SPORE_ROOT).is_dir(), SPORE_ROOT

def provider(operation, request):
    argv = [LOAM, "run", "--root", COMMAND_ROOT, "--root", SPORE_ROOT,
            "engineering", operation, json.dumps(request, separators=(",", ":"))]
    run = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT)
    if run.returncode != 0:
        raise RuntimeError((run.stderr or run.stdout or "provider failed").strip())
    lines = [line for line in run.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError("provider returned no JSON")
    value = json.loads(lines[-1])
    if not value.get("ok"):
        raise RuntimeError(f"provider typed error: {value}")
    value["_argv"] = argv
    return value

def table(headers, rows):
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return HTML("<table style='border-collapse:collapse;font:13px system-ui;margin:8px 0'>"
                "<thead><tr>" + "".join(f"<th style='text-align:left;border-bottom:1px solid #94a3b8;padding:4px 8px'>{h}</th>" for h in headers) + "</tr></thead>"
                f"<tbody>{body}</tbody></table>")

print("provider roots", COMMAND_ROOT, SPORE_ROOT)
"""),
    code("""
design_ron = (ROOT / "artifacts/journals-transmog-enclosure-1212/enclosure-coupon.ron").read_text(encoding="utf-8")
geometry_response = provider("geometry", {"design_ron": design_ron, "label": "enclosure-coupon"})
geometry = geometry_response["geometry"]
scene = geometry_response["scene"]
scene["selected_marker"] = "feature-2"
(OUT / "provider-geometry.json").write_text(json.dumps(geometry, indent=2), encoding="utf-8")
(OUT / "provider-scene.json").write_text(json.dumps(scene, indent=2), encoding="utf-8")

g = geometry["geometry"]
dfm = geometry["dfm"]
wall = geometry["wall_thickness"]
material = geometry["material"]
expected_volume = 34622.364526613404
expected_mass = material["density_kg_m3"] * g["volume_mm3"] / 1.0e9
assert abs(g["volume_mm3"] - expected_volume) < 1e-6, g["volume_mm3"]
assert g["triangles"] == 1764 and g["vertices"] == 880
assert g["bbox_mm"]["size"] == [60.0, 60.0, 15.0]
assert abs(material["mass_kg"] - expected_mass) < 1e-12
assert dfm["summary"] == {"total": 4, "blockers": 1, "warnings": 2, "notes": 1}
assert dfm["verdict"] == "blocked"
assert len(dfm["findings"]) == 4 and len(geometry["features"]) == 5 and len(scene["markers"]) == 5
assert wall["min_mm"] > 0 and wall["max_mm"] >= wall["min_mm"]
assert geometry_response["provider"].startswith("transmog-kernel@0.1.1-drafting")

display(Markdown(f"**Provider:** `{geometry_response['provider']}`  \\n"
                 f"**Design SHA-256:** `{geometry_response['design_sha256']}`  \\n"
                 f"**Mesh content hash:** `{geometry_response['mesh_content_hash']}`  \\n"
                 f"**Placed parts:** {geometry['assembly']['placed_parts']}"))
display(table(["quantity", "measured", "unit"], [
    ["volume", f"{g['volume_mm3']:.9f}", "mm³"],
    ["surface area", f"{g['surface_area_mm2']:.6f}", "mm²"],
    ["mass (ρ·V)", f"{material['mass_kg']:.12f}", "kg"],
    ["vertices / triangles", f"{g['vertices']} / {g['triangles']}", "count"],
    ["bbox", " × ".join(f"{v:.3f}" for v in g["bbox_mm"]["size"]), "mm"],
    ["ray wall min / max", f"{wall['min_mm']:.6f} / {wall['max_mm']:.6f}", "mm"],
    ["DFM", f"{dfm['verdict']} · {dfm['summary']['total']} findings", "count"],
]))
display(table(["rule", "severity", "family", "feature", "measured", "limit", "units"],
              [[f["rule"], f["severity"], f["family"] or "—", f.get("feature_id") or "—",
                f"{f['measured']:.6g}", f"{f['limit']:.6g}", f["units"]] for f in dfm["findings"]]))
"""),
    code("""
stackup_response = provider("stackup", {
    "outer_d_mm": 10.770,
    "inner_d_mm": 10.160,
    "pitch_mm": 82.55,
    "tolerance_class": "m",
})
s = stackup_response
nominal = s["outer_d_mm"] - s["inner_d_mm"] if "outer_d_mm" in s else 10.770 - 10.160
assert abs(s["nominal_clearance_mm"] - nominal) < 1e-12
assert s["tolerance_class"] == "ISO 2768-m"
assert abs(s["diameter_tolerance_mm"] - 0.2) < 1e-12
assert abs(s["pitch_tolerance_mm"] - 0.3) < 1e-12
assert abs(s["worst_clearance_mm"] - (nominal - s["diameter_tolerance_mm"] - s["diameter_tolerance_mm"])) < 1e-12
assert abs(s["worst_mismatch_mm"] - 2.0 * s["pitch_tolerance_mm"]) < 1e-12
assert abs(s["margin_mm"] - (s["worst_clearance_mm"] - s["worst_mismatch_mm"])) < 1e-12
assert s["assembles"] is False and s["margin_mm"] < 0
(OUT / "provider-stackup.json").write_text(json.dumps(s, indent=2), encoding="utf-8")
display(Markdown(f"**Provider:** `{s['provider']}`"))
display(table(["nominal", "worst clearance", "pitch mismatch", "margin", "assembles"], [[
    f"{s['nominal_clearance_mm']:.3f} mm", f"{s['worst_clearance_mm']:.3f} mm",
    f"{s['worst_mismatch_mm']:.3f} mm", f"{s['margin_mm']:.3f} mm", str(s['assembles']).lower()]]))
"""),
    code("""
fk_response = provider("fk", {"link1_mm": 1000.0, "link2_mm": 600.0, "q1_rad": 0.7, "q2_rad": -1.1})
pose = fk_response["pose"]
assert abs(pose["x-mm"] - 1317.4787836862195) < 1e-9
assert abs(pose["y-mm"] - 410.5666818525008) < 1e-9
assert abs(pose["z-mm"]) < 1e-12
assert abs(pose["qw"] - 0.9800665778412416) < 1e-12
ik_response = provider("ik", {
    "link1_mm": 1000.0, "link2_mm": 600.0, "target": pose,
    "initial_q1_rad": 0.0, "initial_q2_rad": 0.0,
    "max_iterations": 200, "position_tolerance_mm": 1e-6, "orientation_tolerance_rad": 1e-6,
})
assert ik_response["converged"] is True
assert ik_response["iterations"] == 4
assert ik_response["position_error_mm"] < 1e-5
assert abs(ik_response["q1_rad"] - 0.7) < 1e-6 and abs(ik_response["q2_rad"] + 1.1) < 1e-6
(OUT / "provider-robotics.json").write_text(json.dumps({"fk": fk_response, "ik": ik_response}, indent=2), encoding="utf-8")
display(Markdown(f"**Provider:** `{fk_response['provider']}`  \\n**Model:** {fk_response['model']}"))
display(table(["operation", "x mm", "y mm", "q1 rad", "q2 rad", "position error mm", "converged"], [
    ["FK", f"{pose['x-mm']:.6f}", f"{pose['y-mm']:.6f}", "0.700000", "-1.100000", "—", "—"],
    ["IK", f"{ik_response['pose']['x-mm']:.6f}", f"{ik_response['pose']['y-mm']:.6f}",
     f"{ik_response['q1_rad']:.9f}", f"{ik_response['q2_rad']:.9f}",
     f"{ik_response['position_error_mm']:.3e}", str(ik_response['converged']).lower()]]))
"""),
    code("""
# Mu generic WebGPU scene: the same typed scene the browser check loads.
scene_dir = OUT / "provider-scene"
scene_dir.mkdir(exist_ok=True)
(scene_dir / "scene.json").write_text(json.dumps(scene), encoding="utf-8")
shutil.copy2(ROOT / "integrations/jupyter/mu_trajectory3d.js", scene_dir / "mu_trajectory3d.js")
shutil.copy2(ROOT / "integrations/jupyter/mu_trajectory3d_static.py", scene_dir / "mu_trajectory3d_static.py")
sys.path.insert(0, str(ROOT / "integrations/jupyter"))
from mu_trajectory3d_static import trajectory_svg
svg = trajectory_svg(scene)
(OUT / "provider-scene-cached.svg").write_text(svg, encoding="utf-8")
display(Markdown("Cached-to-live contract: this script-free Mu poster is available on cold reopen; "
                 "the live WebGPU scene is `provider-scene/` and is exercised below."))
display(HTML(svg))
"""),
    code("""
browser_script = ROOT / "scripts/browser_check_engineering_provider.py"
browser_prefix = OUT / "engineering-provider-browser"
run = subprocess.run([sys.executable, str(browser_script), str(scene_dir), str(browser_prefix)],
                     capture_output=True, text=True, timeout=180)
(OUT / "browser-check.log").write_text((run.stdout or "") + (run.stderr or ""), encoding="utf-8")
if run.returncode != 0:
    raise RuntimeError((run.stderr or run.stdout or "browser check failed").strip())
browser = json.loads(browser_prefix.with_suffix(".json").read_text(encoding="utf-8"))
assert browser["initial"]["scene"]["kind"] == "mesh"
assert browser["initial"]["scene"]["points"] == 1764
assert browser["initial"]["scene"]["markers"] == 5
assert browser["orbit"]["before_yaw"] != browser["orbit"]["after_yaw"]
assert browser["zoom"]["after"] > browser["zoom"]["before"]
display(Markdown(f"**Browser backend:** `{browser['mode']}` · adapter `{browser['adapter']}` · "
                 f"orbit yaw `{browser['orbit']['before_yaw']:.3f} → {browser['orbit']['after_yaw']:.3f}` · "
                 f"zoom `{browser['zoom']['before']:.3f} → {browser['zoom']['after']:.3f}`"))
display(Image(filename=str(browser_prefix.with_suffix(".png")), width=1100))
"""),
    code("""
verification = {
    "schema": "journals.engineering.provider.verification.v1",
    "provider": geometry_response["provider"],
    "plugin": "fpl.engineering.native",
    "interface": "fpl:engineering/native@0.1.0",
    "tend_package": "journals-transmog@0.2.0",
    "geometry": {
        "volume_mm3": g["volume_mm3"],
        "mass_kg": material["mass_kg"],
        "vertices": g["vertices"],
        "triangles": g["triangles"],
        "bbox_mm": g["bbox_mm"],
        "dfm_summary": dfm["summary"],
        "dfm_verdict": dfm["verdict"],
        "wall_mm": {"min": wall["min_mm"], "max": wall["max_mm"]},
    },
    "stackup": {k: s[k] for k in ("nominal_clearance_mm", "worst_clearance_mm", "worst_mismatch_mm",
                                  "diameter_tolerance_mm", "pitch_tolerance_mm", "margin_mm", "assembles")},
    "robotics": {"fk": fk_response["pose"], "ik": {
        "q1_rad": ik_response["q1_rad"], "q2_rad": ik_response["q2_rad"],
        "iterations": ik_response["iterations"],
        "position_error_mm": ik_response["position_error_mm"],
        "orientation_error_rad": ik_response["orientation_error_rad"],
        "converged": ik_response["converged"],
    }},
    "browser": {"mode": browser["mode"], "adapter": browser["adapter"],
                "triangles": browser["initial"]["scene"]["points"],
                "markers": browser["initial"]["scene"]["markers"],
                "orbit": browser["orbit"], "zoom": browser["zoom"]},
    "checks": {"geometry": True, "stackup": True, "fk": True, "ik": True, "browser": True},
    "not_claimed": ["no FEA solve", "no CFD solve", "no CAM toolpath", "no manufacturing release",
                    "no weapon optimization or targeting"],
}
(OUT / "provider-verification.json").write_text(json.dumps(verification, indent=2), encoding="utf-8")
print(json.dumps(verification["checks"]))
"""),
]

nb = {
    "cells": cells,
    "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python", "version": "3"},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}
OUT.write_text(json.dumps(nb, indent=1) + "\n", encoding="utf-8")
print(OUT)
