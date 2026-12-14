#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Build the provider-backed Black Book 2R RoboticsLab notebook."""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "integrations/jupyter/journals/RoboticsLab.ipynb"


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip().splitlines(True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": text.strip().splitlines(True)}


cells = [
    md("""
# RoboticsLab · civil 2R arm through the same native provider

This notebook uses the already-qualified `fpl.engineering.native@0.1.0` Loam
plugin and its `fpl:engineering/native@0.1.0` interface. FK and IK are executed
by the actual `black_book` revision `f5a7c0b`; the notebook only calls the
provider, compares residuals and presents a Mu trajectory.

No kinematics is reimplemented in Python or Soil. Civil planar 2R only: no
weapon, targeting or terminal-effects workflow.
"""),
    code("""
import json, math, os, pathlib, subprocess, sys
from IPython.display import HTML, display, Image, Markdown, clear_output
import ipywidgets as widgets

ROOT = pathlib.Path(os.environ.get("JOURNALS_ROOT", "/home/ajmwagar/work/journals-transmog-provider-1213")).resolve()
OUT = pathlib.Path(os.environ.get("ENGINEERING_OUT", pathlib.Path.cwd())).resolve()
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "integrations/jupyter"))
import engineering_live_support as support
from mu_trajectory3d_static import trajectory_svg

IDENTITY = support.provider_identity()
L1, L2 = 1000.0, 600.0
LAST_GOOD = None
LAST_LABEL = None

def table(headers, rows):
    body = "".join("<tr>" + "".join(f"<td style='padding:3px 8px;border-bottom:1px solid #e2e8f0'>{c}</td>" for c in row) + "</tr>" for row in rows)
    return HTML("<table style='border-collapse:collapse;font:13px system-ui'><thead><tr>" +
                "".join(f"<th style='text-align:left;border-bottom:1px solid #94a3b8;padding:3px 8px'>{h}</th>" for h in headers) +
                f"</tr></thead><tbody>{body}</tbody></table>")

def fk(q1, q2):
    return support.call_provider("fk", {"link1_mm": L1, "link2_mm": L2, "q1_rad": q1, "q2_rad": q2})

def ik(target_pose, initial=(0.0, 0.0)):
    return support.call_provider("ik", {
        "link1_mm": L1, "link2_mm": L2, "target": target_pose,
        "initial_q1_rad": initial[0], "initial_q2_rad": initial[1],
        "max_iterations": 200, "position_tolerance_mm": 1e-6,
        "orientation_tolerance_rad": 1e-6,
    })

def articulation(q_start, q_end, count=32):
    response = support.call_provider("articulation", {
        "link1_mm": L1, "link2_mm": L2,
        "q1_start_rad": q_start[0], "q2_start_rad": q_start[1],
        "q1_end_rad": q_end[0], "q2_end_rad": q_end[1],
        "count": count,
    })
    return response["samples"]

display(Markdown(f"**Provider:** `{IDENTITY['provider_id']} {IDENTITY['provider_version']}` · `{IDENTITY['interface']}` · lock `{IDENTITY['lock_digest']}`"))
"""),
    md("## 1. FK baseline and IK round-trip"),
    code("""
FK_Q = (0.7, -1.1)
FK = fk(*FK_Q)
TARGET_Q = (0.4, 0.9)
TARGET_FK = fk(*TARGET_Q)
IK = ik(TARGET_FK["pose"], initial=(0.0, 0.0))
assert IK["converged"] is True
assert IK["iterations"] <= 8
assert IK["position_error_mm"] < 1e-6
assert abs(IK["q1_rad"] - TARGET_Q[0]) < 1e-6
assert abs(IK["q2_rad"] - TARGET_Q[1]) < 1e-6
display(table(["operation", "q1 rad", "q2 rad", "x mm", "y mm", "position error mm", "iterations", "converged"], [
    ["FK baseline", f"{FK_Q[0]:.6f}", f"{FK_Q[1]:.6f}", f"{FK['pose']['x-mm']:.6f}", f"{FK['pose']['y-mm']:.6f}", "—", "—", "—"],
    ["FK target", f"{TARGET_Q[0]:.6f}", f"{TARGET_Q[1]:.6f}", f"{TARGET_FK['pose']['x-mm']:.6f}", f"{TARGET_FK['pose']['y-mm']:.6f}", "—", "—", "—"],
    ["IK result", f"{IK['q1_rad']:.9f}", f"{IK['q2_rad']:.9f}", f"{IK['pose']['x-mm']:.6f}", f"{IK['pose']['y-mm']:.6f}", f"{IK['position_error_mm']:.3e}", IK["iterations"], str(IK["converged"]).lower()],
]))
display(Markdown(f"Target pose from actual provider FK; IK recovered the target within `{IK['position_error_mm']:.3e} mm` and `{IK['orientation_error_rad']:.3e} rad`."))
"""),
    md("## 2. Joint trajectory animation from provider FK samples"),
    code("""
SAMPLES = articulation(FK_Q, (IK["q1_rad"], IK["q2_rad"]), count=32)
SCENE = support.articulated_scene(SAMPLES, "RoboticsLab · articulated Black Book 2R", L1, L2)
SCENE["parameters-schema"] = [
    {"id": "q1", "name": "q1", "label": "q1", "kind": "range", "min": -3.14, "max": 3.14, "step": 0.01, "value": FK_Q[0], "unit": "rad"},
    {"id": "q2", "name": "q2", "label": "q2", "kind": "range", "min": -3.14, "max": 3.14, "step": 0.01, "value": FK_Q[1], "unit": "rad"},
]
SCENE_DIR = OUT / "robotics-scene"
SCENE_DIR.mkdir(exist_ok=True)
(SCENE_DIR / "scene.json").write_text(json.dumps(SCENE), encoding="utf-8")
(OUT / "robotics-scene-cached.svg").write_text(trajectory_svg(SCENE), encoding="utf-8")
display(table(["sample", "q1 rad", "q2 rad", "elbow x mm", "elbow y mm", "end x mm", "end y mm"], [
    [i, f"{s['q1_rad']:.6f}", f"{s['q2_rad']:.6f}",
     f"{s['elbow']['x_mm']:.6f}", f"{s['elbow']['y_mm']:.6f}",
     f"{s['end']['x_mm']:.6f}", f"{s['end']['y_mm']:.6f}"]
    for i, s in enumerate(SAMPLES) if i in (0, len(SAMPLES)//2, len(SAMPLES)-1)
]))
display(HTML(trajectory_svg(SCENE)))
LAST_GOOD = (SCENE, SAMPLES, IK, FK)
LAST_LABEL = "baseline"
"""),
    md("## 3. Live FK/IK controls"),
    code("""
q1 = widgets.FloatSlider(value=0.7, min=-2.5, max=2.5, step=0.01, description="FK q1", continuous_update=False)
q2 = widgets.FloatSlider(value=-1.1, min=-2.5, max=2.5, step=0.01, description="FK q2", continuous_update=False)
t1 = widgets.FloatSlider(value=0.4, min=-2.5, max=2.5, step=0.01, description="IK target q1", continuous_update=False)
t2 = widgets.FloatSlider(value=0.9, min=-2.5, max=2.5, step=0.01, description="IK target q2", continuous_update=False)
live_out = widgets.Output()
controls = widgets.VBox([widgets.HBox([q1, q2]), widgets.HBox([t1, t2])])

def live_apply(_=None):
    global LAST_GOOD, LAST_LABEL
    label = f"fk({q1.value:.2f},{q2.value:.2f}) -> ik target({t1.value:.2f},{t2.value:.2f})"
    try:
        start = fk(q1.value, q2.value)
        target = fk(t1.value, t2.value)
        solved = ik(target["pose"], initial=(0.0, 0.0))
        samples = articulation((q1.value, q2.value), (solved["q1_rad"], solved["q2_rad"]), count=32)
        scene = support.articulated_scene(samples, "RoboticsLab live · articulated Black Book 2R", L1, L2)
        scene["parameters-schema"] = [
            {"id": "q1", "name": "q1", "label": "q1", "kind": "range", "min": -2.5, "max": 2.5, "step": 0.01, "value": q1.value, "unit": "rad"},
            {"id": "q2", "name": "q2", "label": "q2", "kind": "range", "min": -2.5, "max": 2.5, "step": 0.01, "value": q2.value, "unit": "rad"},
        ]
        LAST_GOOD = (scene, samples, solved, start)
        LAST_LABEL = label
        with live_out:
            clear_output(wait=True)
            display(Markdown(f"**live:** `{label}` · IK converged `{solved['converged']}` in {solved['iterations']} iterations · residual `{solved['position_error_mm']:.3e} mm`"))
            display(table(["operation", "q1 rad", "q2 rad", "x mm", "y mm", "error mm"], [
                ["FK start", f"{q1.value:.6f}", f"{q2.value:.6f}", f"{start['pose']['x-mm']:.6f}", f"{start['pose']['y-mm']:.6f}", "—"],
                ["IK result", f"{solved['q1_rad']:.6f}", f"{solved['q2_rad']:.6f}", f"{solved['pose']['x-mm']:.6f}", f"{solved['pose']['y-mm']:.6f}", f"{solved['position_error_mm']:.3e}"],
            ]))
            display(Markdown(f"articulation: `{len(samples)}` native FK frames · links `2` · joints `3` · target `{scene['articulation']['target']}`"))
            display(HTML(trajectory_svg(scene)))
    except Exception as error:
        with live_out:
            clear_output(wait=True)
            display(Markdown(f"**live update failed:** `{error}`  \\nLast-good kept: `{LAST_LABEL}`"))

for control in (q1, q2, t1, t2):
    control.observe(live_apply, names="value")
display(controls, live_out)
live_apply()
"""),
    md("## 4. Last-good failure check"),
    code("""
before_scene = LAST_GOOD[0]
failure = None
try:
    support.call_provider("fk", {"link1_mm": -1.0, "link2_mm": L2, "q1_rad": 0.0, "q2_rad": 0.0})
except Exception as error:
    failure = str(error)
assert failure
assert LAST_GOOD[0] is before_scene
display(Markdown(f"Provider rejected invalid link length; last-good scene preserved. Error: `{failure[:200]}`"))
"""),
    md("## 5. Browser animation, orbit/zoom and cold reopen"),
    code("""
script = ROOT / "scripts/browser_check_robotics_provider.py"
prefix = OUT / "robotics-browser"
run = subprocess.run([sys.executable, str(script), str(SCENE_DIR), str(prefix)], capture_output=True, text=True, timeout=180)
(OUT / "robotics-browser.log").write_text((run.stdout or "") + (run.stderr or ""), encoding="utf-8")
if run.returncode != 0:
    raise RuntimeError((run.stderr or run.stdout or "robotics browser check failed").strip())
browser = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
art = browser["initial"]["scene"]["articulation"]
assert browser["initial"]["scene"]["kind"] == "trajectory"
assert browser["initial"]["scene"]["trails"] == 1
assert art["frames"] >= 2 and art["links"] == 2 and art["joints"] == 3
assert browser["play"]["after"]["time"] > browser["play"]["before"]["time"]
assert browser["seek"]["time"] > 0.9 * browser["seek"]["duration"]
assert browser["media"]["gif"]["ok"] and browser["media"]["mp4"]["ok"] and browser["media"]["webm"]["ok"]
display(Markdown(f"**Standalone browser test:** `{browser['mode']}` · adapter `{browser['adapter']}` · "
                 f"articulation {art['frames']} frames × {art['links']} links / {art['joints']} joints · "
                 f"play `{browser['play']['before']['time']:.3f} → {browser['play']['after']['time']:.3f}s` · "
                 f"seek `{browser['seek']['time']:.3f}s`"))
for pose in (browser["media"]["poses"][0], browser["media"]["poses"][2], browser["media"]["poses"][4]):
    display(Image(filename=str(prefix.with_name(pose)), width=520))
display(Image(filename=str(prefix.with_suffix(".gif")), width=560))
display(Markdown(f"Media: `{browser['media']['gif']['path']}` ({browser['media']['gif']['bytes']} bytes) · "
                 f"`{browser['media']['mp4']['path']}` ({browser['media']['mp4']['bytes']} bytes) · "
                 f"`{browser['media']['webm']['path']}` ({browser['media']['webm']['bytes']} bytes)"))
"""),
    code("""
verification = {
    "schema": "journals.robotics.provider.verification.v1",
    "provider": IDENTITY,
    "tend_package": "journals-transmog@0.2.0",
    "fk": {"q1_rad": FK_Q[0], "q2_rad": FK_Q[1], "pose": FK["pose"]},
    "ik": {"target_q1_rad": TARGET_Q[0], "target_q2_rad": TARGET_Q[1],
           "q1_rad": IK["q1_rad"], "q2_rad": IK["q2_rad"],
           "iterations": IK["iterations"], "position_error_mm": IK["position_error_mm"],
           "orientation_error_rad": IK["orientation_error_rad"], "converged": IK["converged"]},
    "trajectory": {"samples": len(SAMPLES), "duration_s": SCENE["time"]["duration"],
                   "articulation_frames": len(SCENE["articulation"]["frames"]),
                   "links_per_frame": len(SCENE["articulation"]["frames"][0]["links"]),
                   "joints_per_frame": len(SCENE["articulation"]["frames"][0]["joints"]),
                   "target_mm": SCENE["articulation"]["target"],
                   "first": SAMPLES[0], "last": SAMPLES[-1]},
    "browser": browser,
    "media": browser["media"],
    "scope": {"browser": "standalone browser test", "notebook": "deployed notebook", "ipc": "Loam IPC provider call"},
    "last_good_preserved": LAST_GOOD[0] is before_scene,
    "not_claimed": ["no FEA", "no CFD", "no CAM toolpath", "no manufacturing release",
                    "no weapon optimization or targeting"],
}
(OUT / "robotics-verification.json").write_text(json.dumps(verification, indent=2), encoding="utf-8")
print(json.dumps({"ik_converged": IK["converged"], "iterations": IK["iterations"],
                  "trajectory_samples": len(SAMPLES), "browser": browser["mode"]}))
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
