#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Shared orchestration for the live engineering notebooks/browser checks.

This module contains no CAD, tolerance or robotics math. It only:
  * patches authored DesignDocument parameter values;
  * invokes the installed `engineering` Loam command;
  * compares provider findings and summaries.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
from typing import Any

ROOT = pathlib.Path(os.environ.get("JOURNALS_ROOT", "/home/ajmwagar/work/journals-transmog-provider-1213")).resolve()
LOAM = os.environ.get("ENGINEERING_LOAM") or shutil.which("loam") or "/usr/local/bin/loam"
COMMAND_ROOT = pathlib.Path(os.environ.get("ENGINEERING_COMMAND_ROOT", str(ROOT / ".scratch/engineering-provider/commands")))
SPORE_ROOT = pathlib.Path(os.environ.get("ENGINEERING_SPORE_ROOT", str(ROOT / ".scratch/engineering-provider/spores")))
TIMEOUT = float(os.environ.get("ENGINEERING_TIMEOUT", "180"))

BASELINE_RON = ROOT / "artifacts/journals-transmog-enclosure-1212/enclosure-coupon.ron"
HOLE_AUTHORED = "authored"
HOLE_THROUGH = "through-5.0"


def call_provider(operation: str, request: dict[str, Any]) -> dict[str, Any]:
    argv = [LOAM, "run", "--root", str(COMMAND_ROOT), "--root", str(SPORE_ROOT),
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


def provider_identity() -> dict[str, Any]:
    run = subprocess.run([LOAM, "plugin", "list", "--json", "--root", str(SPORE_ROOT)],
                         capture_output=True, text=True, timeout=60)
    if run.returncode != 0:
        raise RuntimeError((run.stderr or run.stdout or "plugin list failed").strip())
    listing = json.loads(run.stdout)
    match = next(item for item in listing.get("plugins", [])
                 if item.get("interface") == "fpl:engineering/native@0.1.0")
    return {
        "provider_id": match["provider_id"],
        "provider_version": match["provider_version"],
        "interface": match["interface"],
        "kind": match["kind"],
        "lock_digest": match["lock_digest"],
        "signed": match["signed"],
        "dev": match["dev"],
        "command_roots": [str(COMMAND_ROOT), str(SPORE_ROOT)],
    }


def patch_design(ron: str, pocket_width_mm: float, hole_mode: str) -> str:
    """Patch authored parameter values in the design document.

    This rewrites only `DesignValue(value_mm: ...)` inputs and one authored
    blind/through-hole choice. It does not compute geometry.
    """
    if not (6.0 <= float(pocket_width_mm) <= 18.0):
        raise ValueError("pocket width must be 6..18 mm")

    # Pocket width: only inside FeatureId(5)'s block.
    pattern = re.compile(r"(id: FeatureId\(5\).*?width: DesignValue\(value_mm: )([0-9.]+)", re.S)

    def width_repl(match: re.Match[str]) -> str:
        return match.group(1) + f"{float(pocket_width_mm):.1f}"

    ron, count = pattern.subn(width_repl, ron, count=1)
    if count != 1:
        raise ValueError("could not locate pocket width in design")

    # Blind-hole authored variant or a standard 5.0 mm through-hole variant.
    hole_pattern = re.compile(
        r'(            id: FeatureId\(6\).*?op: Manufactured\(Bore\(\n)'
        r'                diameter: DesignValue\(value_mm: [0-9.]+, provenance: Authored\), depth: DesignValue\(value_mm: [0-9.]+, provenance: Authored\),\n'
        r'                cap_height: None, cap: [A-Za-z]+, blind: (?:true|false),',
        re.S,
    )
    if hole_mode == HOLE_AUTHORED:
        block = (
            '            id: FeatureId(6), name: Some("Non-standard blind flat-bottom hole"), body: BodyId(0), enabled: true,\n'
            '            op: Manufactured(Bore(\n'
            '                diameter: DesignValue(value_mm: 5.5, provenance: Authored), depth: DesignValue(value_mm: 7.0, provenance: Authored),\n'
            '                cap_height: None, cap: Flat, blind: true,'
        )
    elif hole_mode == HOLE_THROUGH:
        block = (
            '            id: FeatureId(6), name: Some("Standard through hole"), body: BodyId(0), enabled: true,\n'
            '            op: Manufactured(Bore(\n'
            '                diameter: DesignValue(value_mm: 5.0, provenance: Authored), depth: DesignValue(value_mm: 10.0, provenance: Authored),\n'
            '                cap_height: None, cap: Flat, blind: false,'
        )
    else:
        raise ValueError(f"unknown hole mode {hole_mode!r}")
    ron, count = hole_pattern.subn(lambda _m: block, ron, count=1)
    if count != 1:
        raise ValueError("could not locate blind-hole block in design")
    return ron


def geometry_for(ron: str, label: str) -> dict[str, Any]:
    return call_provider("geometry", {"design_ron": ron, "label": label})


def summary(result: dict[str, Any]) -> dict[str, Any]:
    g = result["geometry"]
    return {
        "volume_mm3": g["geometry"]["volume_mm3"],
        "surface_area_mm2": g["geometry"]["surface_area_mm2"],
        "vertices": g["geometry"]["vertices"],
        "triangles": g["geometry"]["triangles"],
        "bbox_mm": g["geometry"]["bbox_mm"]["size"],
        "mass_kg": g["material"]["mass_kg"],
        "wall_min_mm": g["wall_thickness"]["min_mm"],
        "wall_max_mm": g["wall_thickness"]["max_mm"],
        "dfm_summary": g["dfm"]["summary"],
        "dfm_verdict": g["dfm"]["verdict"],
        "findings": {f["rule"]: f for f in g["dfm"]["findings"]},
        "mesh_content_hash": result["mesh_content_hash"],
        "design_sha256": result["design_sha256"],
    }


def finding_diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    b = summary(before)["findings"]
    a = summary(after)["findings"]
    return {
        "removed": sorted(set(b) - set(a)),
        "added": sorted(set(a) - set(b)),
        "changed": sorted(rule for rule in set(a) & set(b)
                          if (a[rule]["severity"], a[rule]["measured"], a[rule]["limit"])
                          != (b[rule]["severity"], b[rule]["measured"], b[rule]["limit"])),
    }


def trajectory_scene(fk_samples: list[dict[str, Any]], title: str, link2_mm: float) -> dict[str, Any]:
    """Build a Mu trajectory scene from actual provider FK poses.

    The trail is the end-effector path returned by black_book; no FK value is
    recomputed here. Joint values are carried in the table, not re-derived.
    """
    points = []
    for sample in fk_samples:
        pose = sample["pose"]
        points.append([pose["x-mm"], pose["y-mm"], pose["z-mm"]])
    dt = 1.0 / max(1.0, float(len(points) - 1))
    return {
        "schema": "soil.trajectory3d.scene.v1",
        "provider": "black_book@f5a7c0b34635a48f29b70adad205995ca0f54dd2",
        "title": title,
        "subtitle": "Black Book planar 2R · actual provider FK samples",
        "source": "black_book::kinematics::forward_kinematics via fpl:engineering/native",
        "units": {"x": "mm", "y": "mm", "z": "mm", "t": "s"},
        "parameters": {"model": "planar-2r", "link1_mm": 1000.0, "link2_mm": link2_mm},
        "parameters-schema": [],
        "camera": {"yaw": 0.62, "pitch": 0.36, "distance": 1.9, "zoom": 1.0, "fov_deg": 42},
        "time": {"start": 0.0, "duration": 1.0, "dt": dt, "fps": 30, "loop": True},
        "trails": [
            {"id": "end-effector", "label": "end effector", "color": "#2f6fed", "t0": 0.0, "dt": dt,
             "point-count": len(points), "points": points},
        ],
        "provenance": {
            "schema": "soil.trajectory3d.provenance.v1",
            "model": "planar-2r",
            "provider": "black_book@f5a7c0b34635a48f29b70adad205995ca0f54dd2",
            "source": "black_book::kinematics::forward_kinematics",
            "deterministic": True,
        },
    }


def articulated_scene(samples: list[dict[str, Any]], title: str, link1_mm: float, link2_mm: float) -> dict[str, Any]:
    """Build an articulated Mu scene from native provider FK samples.

    `samples` come from the `articulation` provider method: base, elbow and end
    positions are all black_book FK outputs. This function only arranges them
    for rendering; it does not compute kinematics.
    """
    points = []
    frames = []
    for sample in samples:
        base = {k: float(sample["base"][k]) for k in ("x_mm", "y_mm", "z_mm")}
        elbow = {k: float(sample["elbow"][k]) for k in ("x_mm", "y_mm", "z_mm")}
        end = {k: float(sample["end"][k]) for k in ("x_mm", "y_mm", "z_mm")}
        base_p = [base["x_mm"], base["y_mm"], base["z_mm"]]
        elbow_p = [elbow["x_mm"], elbow["y_mm"], elbow["z_mm"]]
        end_p = [end["x_mm"], end["y_mm"], end["z_mm"]]
        points.append(end_p)
        frames.append({
            "links": [
                {"id": "link1", "label": "link 1", "color": "#38bdf8", "from": base_p, "to": elbow_p},
                {"id": "link2", "label": "link 2", "color": "#f472b6", "from": elbow_p, "to": end_p},
            ],
            "joints": [
                {"id": "base", "label": "base", "color": "#94a3b8", "position": base_p},
                {"id": "elbow", "label": "elbow", "color": "#fbbf24", "position": elbow_p},
                {"id": "end", "label": "end", "color": "#22d3ee", "position": end_p},
            ],
        })
    dt = 1.0 / max(1.0, float(len(points) - 1))
    target = frames[-1]["joints"][2]["position"] if frames else None
    return {
        "schema": "soil.trajectory3d.scene.v1",
        "provider": "black_book@f5a7c0b34635a48f29b70adad205995ca0f54dd2",
        "title": title,
        "subtitle": "Native Black Book FK · articulated 2R links, joints and target",
        "source": "black_book::kinematics::forward_kinematics via fpl:engineering/native articulation",
        "units": {"x": "mm", "y": "mm", "z": "mm", "t": "s"},
        "parameters": {"model": "planar-2r", "link1_mm": link1_mm, "link2_mm": link2_mm},
        "parameters-schema": [],
        "camera": {"yaw": 0.14, "pitch": 0.12, "distance": 1.4, "zoom": 1.18, "fov_deg": 42},
        "bounds": {"x": [-100.0, max(1500.0, link1_mm + link2_mm + 100.0)], "y": [-200.0, 1150.0], "z": [-50.0, 50.0]},
        "presentation": {"background": "#07111f", "foreground": "#cbd5e1", "show_bounds": False, "show_axes": False},
        "time": {"start": 0.0, "duration": 1.0, "dt": dt, "fps": 30, "loop": True},
        "trails": [
            {"id": "end-effector-trace", "label": "end-effector trace", "color": "#2f6fed", "t0": 0.0, "dt": dt,
             "point-count": len(points), "points": points},
        ],
        "articulation": {
            "schema": "soil.trajectory3d.articulation.v1",
            "frames": frames,
            "target": target,
        },
        "provenance": {
            "schema": "soil.trajectory3d.provenance.v1",
            "model": "planar-2r",
            "provider": "black_book@f5a7c0b34635a48f29b70adad205995ca0f54dd2",
            "source": "black_book::kinematics::forward_kinematics",
            "deterministic": True,
        },
    }
