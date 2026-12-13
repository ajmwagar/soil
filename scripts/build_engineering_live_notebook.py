#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Build the live provider-backed EngineeringLabLive notebook."""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "integrations/jupyter/journals/EngineeringLabLive.ipynb"


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip().splitlines(True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": text.strip().splitlines(True)}


cells = [
    md("""
# EngineeringLab live · native Loam parameter updates

This is the live sibling of the cached `EngineeringLab.ipynb`. The cached
notebook is left untouched. Every update here is an actual typed Loam IPC call:

```text
ipywidgets -> loam run engineering geometry
           -> fpl:engineering/native@0.1.0
           -> actual Transmog kernel / DFM / wall field
```

Python only authors parameter values and compares provider results. It does not
compute B-rep volume, DFM rules or wall thickness. A failed update keeps the
last-good scene and tables. Civil engineering only.
"""),
    code("""
import json, os, pathlib, subprocess, sys
from IPython.display import HTML, display, Image, Markdown, clear_output
import ipywidgets as widgets

ROOT = pathlib.Path(os.environ.get("JOURNALS_ROOT", "/home/ajmwagar/work/journals-transmog-provider-1213")).resolve()
OUT = pathlib.Path(os.environ.get("ENGINEERING_OUT", pathlib.Path.cwd())).resolve()
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT / "scripts"))
import engineering_live_support as support

BASE_RON = support.BASELINE_RON.read_text(encoding="utf-8")
IDENTITY = support.provider_identity()
BASELINE = support.geometry_for(BASE_RON, "baseline-authored")
LAST_GOOD = BASELINE
CURRENT_LABEL = "baseline-authored"

def table(headers, rows):
    body = "".join("<tr>" + "".join(f"<td style='padding:3px 8px;border-bottom:1px solid #e2e8f0'>{c}</td>" for c in row) + "</tr>" for row in rows)
    return HTML("<table style='border-collapse:collapse;font:13px system-ui'>"
                "<thead><tr>" + "".join(f"<th style='text-align:left;border-bottom:1px solid #94a3b8;padding:3px 8px'>{h}</th>" for h in headers) + "</tr></thead>"
                f"<tbody>{body}</tbody></table>")

def summary_table(result):
    s = support.summary(result)
    return table(["quantity", "measured", "unit"], [
        ["volume", f"{s['volume_mm3']:.6f}", "mm³"],
        ["surface area", f"{s['surface_area_mm2']:.3f}", "mm²"],
        ["mass", f"{s['mass_kg']:.9f}", "kg"],
        ["vertices / triangles", f"{s['vertices']} / {s['triangles']}", "count"],
        ["bbox", " × ".join(f"{v:.1f}" for v in s["bbox_mm"]), "mm"],
        ["wall min / max", f"{s['wall_min_mm']:.3f} / {s['wall_max_mm']:.3f}", "mm"],
        ["DFM", f"{s['dfm_verdict']} · {s['dfm_summary']['total']} findings", "count"],
        ["mesh hash", s["mesh_content_hash"], "blake/hash"],
    ])

def findings_table(result):
    findings = support.summary(result)["findings"]
    return table(["rule", "severity", "family", "feature", "measured", "limit", "units"],
                 [[f["rule"], f["severity"], f["family"] or "—", f.get("feature_id") or "—",
                   f"{f['measured']:.6g}", f"{f['limit']:.6g}", f["units"]] for f in findings.values()])

def poster(result):
    from mu_trajectory3d_static import trajectory_svg
    return HTML(trajectory_svg(result["scene"]))

sys.path.insert(0, str(ROOT / "integrations/jupyter"))
display(Markdown(f"**Provider:** `{IDENTITY['provider_id']} {IDENTITY['provider_version']}` · "
                 f"`{IDENTITY['interface']}` · lock `{IDENTITY['lock_digest']}`"))
"""),
    md("## 1. Baseline: authored enclosure"),
    code("""
B = support.summary(BASELINE)
display(Markdown(f"**{CURRENT_LABEL}** · design `{B['design_sha256']}` · mesh `{B['mesh_content_hash']}`"))
display(summary_table(BASELINE))
display(findings_table(BASELINE))
display(poster(BASELINE))
"""),
    md("## 2. Authored parameter change: standard 5.0 mm through hole"),
    code("""
THROUGH_RON = support.patch_design(BASE_RON, 12.0, support.HOLE_THROUGH)
THROUGH = support.geometry_for(THROUGH_RON, "through-5.0")
T = support.summary(THROUGH)
DIFF = support.finding_diff(BASELINE, THROUGH)
display(Markdown(f"**through-5.0** · design `{T['design_sha256']}` · mesh `{T['mesh_content_hash']}`"))
display(table(["quantity", "baseline", "through", "delta"], [
    ["volume mm³", f"{B['volume_mm3']:.6f}", f"{T['volume_mm3']:.6f}", f"{T['volume_mm3']-B['volume_mm3']:+.6f}"],
    ["triangles", B["triangles"], T["triangles"], f"{T['triangles']-B['triangles']:+d}"],
    ["wall min mm", f"{B['wall_min_mm']:.3f}", f"{T['wall_min_mm']:.3f}", f"{T['wall_min_mm']-B['wall_min_mm']:+.3f}"],
    ["DFM findings", B["dfm_summary"]["total"], T["dfm_summary"]["total"], f"{T['dfm_summary']['total']-B['dfm_summary']['total']:+d}"],
    ["DFM warnings", B["dfm_summary"]["warnings"], T["dfm_summary"]["warnings"], f"{T['dfm_summary']['warnings']-B['dfm_summary']['warnings']:+d}"],
]))
display(Markdown(f"**Removed rules:** {', '.join(DIFF['removed']) or '—'}  \\n"
                 f"**Added rules:** {', '.join(DIFF['added']) or '—'}  \\n"
                 f"**Changed rules:** {', '.join(DIFF['changed']) or '—'}"))
display(findings_table(THROUGH))
display(poster(THROUGH))
LAST_GOOD = THROUGH
CURRENT_LABEL = "through-5.0"
"""),
    md("## 3. Live controls · native recompute, last-good on failure"),
    code("""
width = widgets.FloatSlider(value=12.0, min=8.0, max=16.0, step=0.5, description="pocket width", continuous_update=False)
hole = widgets.Dropdown(options=[("as authored (5.5 blind)", support.HOLE_AUTHORED), ("standard through 5.0", support.HOLE_THROUGH)], value=support.HOLE_THROUGH, description="blind hole")
live_out = widgets.Output()
controls = widgets.HBox([width, hole])

def live_apply(_=None):
    global LAST_GOOD, CURRENT_LABEL
    label = f"pocket-{width.value:.1f}-{hole.value}"
    try:
        ron = support.patch_design(BASE_RON, width.value, hole.value)
        result = support.geometry_for(ron, label)
        s = support.summary(result)
        diff = support.finding_diff(LAST_GOOD, result)
        LAST_GOOD = result
        CURRENT_LABEL = label
        with live_out:
            clear_output(wait=True)
            display(Markdown(f"**live:** `{label}` · volume `{s['volume_mm3']:.6f}` · "
                             f"{s['dfm_summary']['total']} findings · mesh `{s['mesh_content_hash']}`"))
            display(summary_table(result))
            display(Markdown(f"removed: {', '.join(diff['removed']) or '—'} · added: {', '.join(diff['added']) or '—'} · changed: {', '.join(diff['changed']) or '—'}"))
            display(findings_table(result))
            display(poster(result))
    except Exception as error:
        with live_out:
            clear_output(wait=True)
            display(Markdown(f"**live update failed:** `{error}`  \\nLast-good kept: `{CURRENT_LABEL}` · mesh `{support.summary(LAST_GOOD)['mesh_content_hash']}`"))
            display(summary_table(LAST_GOOD))

width.observe(live_apply, names="value")
hole.observe(live_apply, names="value")
display(controls, live_out)
live_apply()
"""),
    md("## 4. Explicit last-good failure check"),
    code("""
before = support.summary(LAST_GOOD)["mesh_content_hash"]
failure = None
try:
    support.geometry_for(BASE_RON.replace("DesignDocument(", "BrokenDocument(", 1), "invalid")
except Exception as error:
    failure = str(error)
after = support.summary(LAST_GOOD)["mesh_content_hash"]
assert failure and before == after
display(Markdown(f"Provider rejected malformed design; last-good preserved: `{before}`.  \\nError: `{failure[:240]}`"))
"""),
    md("## 5. Live browser interaction and tightly cropped screenshots"),
    code("""
script = ROOT / "scripts/live_engineering_browser.py"
prefix = OUT / "engineering-live-browser"
run = subprocess.run([sys.executable, str(script), str(prefix)], capture_output=True, text=True, timeout=300)
(OUT / "engineering-live-browser.log").write_text((run.stdout or "") + (run.stderr or ""), encoding="utf-8")
if run.returncode != 0:
    raise RuntimeError((run.stderr or run.stdout or "live browser check failed").strip())
browser = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
assert browser["baseline"]["lastGood"]["summary"]["dfm_summary"]["total"] == 4
assert browser["through"]["lastGood"]["summary"]["dfm_summary"]["total"] == 2
assert browser["break"]["preserved"] is True
assert browser["cold_reopen"]["scene"]["kind"] == "mesh"
display(Markdown(f"**Browser:** `{browser['baseline']['api']['mode']}` · adapter `{browser['baseline']['api']['adapter']}`  \\n"
                 f"baseline 4 findings → through 2 findings; last-good preserved; cold reopen rendered."))
for name in ("engineering-live-browser-baseline.png", "engineering-live-browser-through.png", "engineering-live-browser-final.png"):
    display(Image(filename=str(prefix.with_name(name)), width=1200))
"""),
    code("""
verification = {
    "schema": "journals.engineering.live.verification.v1",
    "provider": IDENTITY,
    "tend_package": "journals-transmog@0.2.0",
    "baseline": support.summary(BASELINE),
    "through": support.summary(THROUGH),
    "finding_diff": support.finding_diff(BASELINE, THROUGH),
    "live_last_good": support.summary(LAST_GOOD),
    "last_good_failure_preserved": before == after,
    "browser": browser,
    "not_claimed": ["no FEA", "no CFD", "no CAM toolpath", "no manufacturing release",
                    "no weapon optimization or targeting"],
}
(OUT / "engineering-live-verification.json").write_text(json.dumps(verification, indent=2), encoding="utf-8")
print(json.dumps({"baseline_findings": 4, "through_findings": 2, "last_good": before == after,
                  "browser": browser["baseline"]["api"]["mode"], "cold_reopen": browser["cold_reopen"]["scene"]["kind"]}))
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
