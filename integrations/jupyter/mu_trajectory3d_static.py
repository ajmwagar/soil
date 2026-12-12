# SPDX-License-Identifier: MIT OR Apache-2.0
"""Deterministic, non-interactive fallback for a typed 3D trajectory scene.

The live renderer is ``mu_trajectory3d.MuTrajectory3D``. This module produces the
standard-notebook MIME fallback that survives a cold reopen with no kernel and
no widget manager: one script-free SVG, an optional PNG, and text/plain. It draws
the same compact scene buffers with an isometric camera; it does not simulate,
evaluate Soil, or create a second interactive renderer.
"""
from __future__ import annotations

import base64
import html
import json
import math
import struct

W, H = 960, 560
L, R, T, B = 42, 42, 48, 62
MAX_SVG_BYTES = 2_500_000
SCHEMA = "soil.trajectory3d.scene.v1"


def _esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _num(value, default=0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _fmt(value) -> str:
    number = _num(value)
    absolute = abs(number)
    if absolute and (absolute < 0.01 or absolute >= 100000):
        return f"{number:.1e}"
    if absolute >= 100:
        return f"{number:.0f}"
    if absolute >= 10:
        return f"{number:.1f}"
    return f"{number:.2f}".replace(".00", "")


def _positions(trail):
    count = int(_num(trail.get("point-count"), 0))
    if count < 2:
        return []
    text = trail.get("positions-base64")
    if isinstance(text, str):
        raw = base64.b64decode(text)
        if len(raw) != count * 12:
            raise ValueError("trajectory buffer length does not match point-count")
        values = struct.unpack("<%df" % (count * 3), raw)
        return [(values[i * 3], values[i * 3 + 1], values[i * 3 + 2]) for i in range(count)]
    points = trail.get("points") or []
    return [(_num(p[0]), _num(p[1]), _num(p[2])) for p in points if isinstance(p, (list, tuple)) and len(p) >= 3]


def _bounds(scene, trails):
    bounds = scene.get("bounds") or {}
    out = {}
    for axis, index in (("x", 0), ("y", 1), ("z", 2)):
        pair = bounds.get(axis)
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            out[axis] = (_num(pair[0]), _num(pair[1]))
        else:
            values = [p[index] for _, points in trails for p in points]
            out[axis] = (min(values), max(values)) if values else (0.0, 1.0)
        if out[axis][1] <= out[axis][0]:
            out[axis] = (out[axis][0] - 0.5, out[axis][1] + 0.5)
    return out


def _camera(scene):
    camera = scene.get("camera") or {}
    yaw = _num(camera.get("yaw"), 0.62)
    pitch = _num(camera.get("pitch"), 0.36)
    zoom = max(0.2, min(12.0, _num(camera.get("zoom"), 1.0)))
    return yaw, pitch, zoom


def _project(point, bounds, yaw, pitch, width, height, zoom=1.0):
    # Normalize to a common cube, then rotate and apply a weak perspective.
    center = [(bounds[a][0] + bounds[a][1]) / 2 for a in "xyz"]
    span = max(bounds[a][1] - bounds[a][0] for a in "xyz")
    x = (point[0] - center[0]) / span * 2.0
    y = (point[1] - center[1]) / span * 2.0
    z = (point[2] - center[2]) / span * 2.0
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    rx = cy * x + sy * z
    rz = -sy * x + cy * z
    ry = cp * y - sp * rz
    depth = sp * y + cp * rz
    perspective = 3.2 / max(0.8, 3.2 - depth * 0.42)
    # Zoom changes the effective camera distance without changing the data.
    scale = min(width - L - R, height - T - B) * 0.42 * perspective * max(0.2, min(12.0, zoom))
    return L + (width - L - R) / 2 + rx * scale, T + (height - T - B) / 2 - ry * scale


def _ticks(lo, hi, count=5):
    if not hi > lo:
        return []
    raw = (hi - lo) / max(1, count)
    magnitude = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    normalized = raw / magnitude
    step = (1 if normalized <= 1 else 2 if normalized <= 2 else 5 if normalized <= 5 else 10) * magnitude
    value = math.ceil(lo / step) * step
    out = []
    while value <= hi + step * 1e-6 and len(out) < 40:
        out.append(value)
        value += step
    return out


def trajectory_svg(scene: dict) -> str:
    """Return one bounded, script-free SVG for a trajectory scene."""
    if not isinstance(scene, dict) or scene.get("schema") != SCHEMA:
        raise ValueError(f"expected a {SCHEMA} scene")
    trail_rows = []
    for index, trail in enumerate(scene.get("trails") or []):
        points = _positions(trail)
        if len(points) < 2:
            continue
        trail_rows.append({
            "id": str(trail.get("id") or f"trail-{index}"),
            "label": str(trail.get("label") or trail.get("id") or f"trail-{index}"),
            "color": str(trail.get("color") or "#2563eb"),
            "points": points,
        })
    if not trail_rows:
        raise ValueError("scene has no drawable trails")
    bounds = _bounds(scene, [(row["id"], row["points"]) for row in trail_rows])
    yaw, pitch, zoom = _camera(scene)
    project = lambda p: _project(p, bounds, yaw, pitch, W, H, zoom)
    time = scene.get("time") or {}
    duration = max(1e-9, _num(time.get("duration"), 1))
    progress = max(0.0, min(1.0, _num(time.get("start"), 0) / duration))
    parts = []
    parts.append(f'<rect width="100%" height="100%" fill="#fbfcff"/>')
    # Ground/back planes and a simple bounding cube: honest spatial context.
    cube = [(bounds["x"][i], bounds["y"][j], bounds["z"][k]) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    cube_px = [project(p) for p in cube]
    edges = ((0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3), (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7))
    for a, b in edges:
        parts.append(f'<line x1="{cube_px[a][0]:.2f}" y1="{cube_px[a][1]:.2f}" x2="{cube_px[b][0]:.2f}" y2="{cube_px[b][1]:.2f}" stroke="#dbe3ee" stroke-width="1"/>')
    for tick in _ticks(bounds["z"][0], bounds["z"][1]):
        px, py = project((bounds["x"][0], bounds["y"][0], tick))
        parts.append(f'<text x="{px - 34:.2f}" y="{py + 4:.2f}" text-anchor="end" class="mu-tick">{_esc(_fmt(tick))}</text>')
    for row in trail_rows:
        path = " ".join(("M" if i == 0 else "L") + f"{project(p)[0]:.2f},{project(p)[1]:.2f}" for i, p in enumerate(row["points"]))
        parts.append(f'<path d="{path}" fill="none" stroke="{_esc(row["color"])}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" opacity="0.92"/>')
        x, y = project(row["points"][-1])
        parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.4" fill="{_esc(row["color"])}"/>')
    # Title/legend/parameter/provenance chrome.
    title = _esc(scene.get("title") or "3D trajectory")
    provider = _esc(scene.get("provider") or "")
    params = scene.get("parameters") or {}
    param_text = " · ".join(f"{_esc(k)}={_fmt(v)}" for k, v in params.items() if isinstance(v, (int, float)))
    legend = []
    x0 = L
    for row in trail_rows:
        legend.append(f'<rect x="{x0}" y="{T - 18}" width="10" height="10" rx="2" fill="{_esc(row["color"])}"/><text x="{x0 + 15}" y="{T - 9}" class="mu-legend">{_esc(row["label"])}</text>')
        x0 += 190
    provenance = scene.get("provenance") or {}
    source = _esc(provenance.get("source") or scene.get("source") or "")
    units = scene.get("units") or {}
    note = _esc(f"static fallback · {sum(len(r['points']) for r in trail_rows)} points · {provider} · {source}")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{title}" viewBox="0 0 {W} {H}" width="{W}" height="{H}" data-mu-schema="{SCHEMA}">'
        '<style>'
        '.mu-tick{font:10.5px ui-sans-serif,system-ui,sans-serif;fill:#6b7280}'
        '.mu-legend{font:11px ui-sans-serif,system-ui,sans-serif;fill:#334155}'
        '.mu-axis{font:11px ui-sans-serif,system-ui,sans-serif;fill:#475569}'
        '.mu-note{font:10.5px ui-monospace,monospace;fill:#64748b}'
        '</style>'
        f'{parts[0]}'
        f'<text x="{L}" y="24" font-size="16" font-weight="650" fill="#0f172a">{title}</text>'
        f'<text x="{L}" y="40" font-size="11" fill="#64748b">{param_text}</text>'
        + "".join(parts[1:]) +
        f'<g>{"".join(legend)}</g>'
        f'<text x="{L}" y="{H - 26}" class="mu-axis">x: {_esc(units.get("x") or "x")} · y: {_esc(units.get("y") or "y")} · z: {_esc(units.get("z") or "z")}</text>'
        f'<text x="{L}" y="{H - 10}" class="mu-note">{note}</text>'
        f'<text x="{W - R}" y="{H - 10}" text-anchor="end" class="mu-note">saved poster · no kernel required</text>'
        '</svg>'
    )
    if len(svg.encode("utf-8")) > MAX_SVG_BYTES:
        raise ValueError("static trajectory SVG exceeds the bounded output size")
    lowered = svg.lower()
    if "<script" in lowered or "javascript:" in lowered or "<foreignobject" in lowered:
        raise ValueError("static trajectory SVG contains unsafe content")
    return svg


def png_bytes(svg: str) -> bytes | None:
    """Convert the static SVG to PNG through the existing rsvg-convert tool."""
    import shutil
    import subprocess

    binary = shutil.which("rsvg-convert")
    if not binary:
        return None
    try:
        result = subprocess.run(
            [binary, "-f", "png", "--dpi-x", "144", "--dpi-y", "144"],
            input=svg.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0 or not result.stdout or len(result.stdout) > 5_000_000:
        return None
    return result.stdout


def mime_bundle(scene: dict, include_png: bool = True) -> dict:
    """Standard notebook fallback MIMEs for a typed trajectory scene.

    The typed scene is kept in output metadata by the publish helper; this
    bundle only owns the cold-reopen-safe static representation.
    """
    svg = trajectory_svg(scene)
    bundle = {"image/svg+xml": svg, "text/plain": f"3D trajectory: {scene.get('title') or ''}\n"}
    if include_png:
        png = png_bytes(svg)
        if png:
            bundle["image/png"] = base64.b64encode(png).decode("ascii")
    return bundle


def scene_text(scene: dict) -> str:
    return json.dumps(scene, indent=2, sort_keys=True)
