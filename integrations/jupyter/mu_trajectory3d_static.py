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
MESH_SCHEMA = "soil.mesh3d.scene.v1"


def _esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _num(value, default=0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _finite_num(value, name):
    number = _num(value, None)
    if number is None or not math.isfinite(number):
        raise ValueError(f"{name} is not finite")
    return number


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


def _project(point, bounds, yaw, pitch, width, height, zoom=1.0, with_depth=False):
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
    px = L + (width - L - R) / 2 + rx * scale
    py = T + (height - T - B) / 2 - ry * scale
    return (px, py, depth) if with_depth else (px, py)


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


def _decode_u32(text, expected, name="indices"):
    raw = base64.b64decode(str(text))
    if len(raw) != expected * 4:
        raise ValueError(f"{name} length does not match triangle-count")
    return struct.unpack("<%dI" % expected, raw)


def _field_color(t: float) -> str:
    stops = ((48, 18, 59), (70, 107, 227), (40, 187, 235),
             (56, 231, 153), (161, 252, 60), (255, 199, 38),
             (255, 99, 31), (207, 42, 20), (122, 4, 3))
    value = max(0.0, min(1.0, _num(t)))
    value = 0.15 + 0.85 * value
    u = value * (len(stops) - 1)
    i = min(len(stops) - 2, int(u))
    k = u - i
    a, b = stops[i], stops[i + 1]
    return "rgb(%d,%d,%d)" % tuple(round(a[j] + (b[j] - a[j]) * k) for j in range(3))


def _mesh_svg(scene: dict) -> str:
    if not isinstance(scene, dict) or scene.get("schema") != MESH_SCHEMA:
        raise ValueError(f"expected a {MESH_SCHEMA} scene")
    mesh = scene.get("mesh") or {}
    vc = int(mesh.get("vertex-count") or 0)
    tc = int(mesh.get("triangle-count") or 0)
    if vc < 3 or tc < 1 or vc > 250000 or tc > 500000:
        raise ValueError("mesh size is outside the bounded contract")
    raw = base64.b64decode(mesh.get("positions-base64") or "")
    if len(raw) != vc * 12:
        raise ValueError("mesh positions length does not match vertex-count")
    flat = struct.unpack("<%df" % (vc * 3), raw)
    points = [(flat[i * 3], flat[i * 3 + 1], flat[i * 3 + 2]) for i in range(vc)]
    indices = _decode_u32(mesh.get("indices-base64"), tc * 3)
    if any(index >= vc for index in indices):
        raise ValueError("mesh index is outside the vertex buffer")
    fields = scene.get("fields") or []
    field = fields[0] if isinstance(fields, list) and fields else None
    values = None
    if isinstance(field, dict):
        raw_values = base64.b64decode(field.get("values-base64") or "")
        if len(raw_values) != vc * 4:
            raise ValueError("field values length does not match vertex-count")
        values = struct.unpack("<%df" % vc, raw_values)
    bounds = scene.get("bounds") or {}
    b = {}
    for axis, index in (("x", 0), ("y", 1), ("z", 2)):
        pair = bounds.get(axis)
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            lo, hi = _finite_num(pair[0], f"bounds.{axis}[0]"), _finite_num(pair[1], f"bounds.{axis}[1]")
            if hi < lo:
                raise ValueError(f"bounds.{axis} maximum is below its minimum")
            b[axis] = (lo, hi)
        else:
            b[axis] = (min(p[index] for p in points), max(p[index] for p in points))
        if b[axis][1] <= b[axis][0]:
            b[axis] = (b[axis][0] - 0.5, b[axis][1] + 0.5)
    yaw, pitch, zoom = _camera(scene)
    project = lambda p: _project(p, b, yaw, pitch, W, H, zoom, True)
    actual_min = min(values) if values else 0.0
    actual_max = max(values) if values else 1.0
    fmin = _finite_num(field.get("min"), "field.min") if field and field.get("min") is not None else actual_min
    fmax = _finite_num(field.get("max"), "field.max") if field and field.get("max") is not None else actual_max
    if fmax < fmin:
        raise ValueError("field maximum is below its minimum")
    tolerance = max(1e-6, abs(fmax - fmin) * 1e-6)
    if values and (actual_min < fmin - tolerance or actual_max > fmax + tolerance):
        raise ValueError("field values fall outside the declared range")
    if not fmax > fmin:
        fmax = fmin + 1
    light = (0.45, 0.72, 0.53)
    ll = math.sqrt(sum(c * c for c in light)) or 1.0
    tris = []
    for t in range(tc):
        ia, ib, ic = indices[t * 3], indices[t * 3 + 1], indices[t * 3 + 2]
        a, bb, c = points[ia], points[ib], points[ic]
        u = (bb[0] - a[0], bb[1] - a[1], bb[2] - a[2])
        v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        nl = math.sqrt(sum(x * x for x in n)) or 1.0
        shade = 0.40 + 0.60 * abs(sum(n[i] / nl * light[i] for i in range(3)) / ll)
        pa, pb, pc = project(a), project(bb), project(c)
        depth = (pa[2] + pb[2] + pc[2]) / 3.0
        tval = ((values[ia] - fmin) / (fmax - fmin)) if values else 0.5
        color = _field_color(tval)
        rgb = tuple(int(color[4:-1].split(",")[i]) for i in range(3))
        tris.append((depth, pa, pb, pc, "rgb(%d,%d,%d)" % tuple(round(x * shade) for x in rgb)))
    tris.sort(key=lambda row: row[0], reverse=True)
    parts = ['<rect width="100%" height="100%" fill="#fbfcff"/>']
    # Bounding cube plus z ticks.
    cube = [(b["x"][i], b["y"][j], b["z"][k]) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    cube_px = [project(p) for p in cube]
    edges = ((0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3), (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7))
    for a, bb in edges:
        parts.append(f'<line x1="{cube_px[a][0]:.2f}" y1="{cube_px[a][1]:.2f}" x2="{cube_px[bb][0]:.2f}" y2="{cube_px[bb][1]:.2f}" stroke="#dbe3ee" stroke-width="1"/>')
    for tick in _ticks(b["z"][0], b["z"][1]):
        px, py, _ = project((b["x"][0], b["y"][0], tick))
        parts.append(f'<text x="{px - 34:.2f}" y="{py + 4:.2f}" text-anchor="end" class="mu-tick">{_esc(_fmt(tick))}</text>')
    for _, pa, pb, pc, color in tris:
        parts.append(f'<path d="M{pa[0]:.2f},{pa[1]:.2f} L{pb[0]:.2f},{pb[1]:.2f} L{pc[0]:.2f},{pc[1]:.2f} Z" fill="{color}" stroke="{color}" stroke-width="0.4"/>')
    selected_marker = str(scene.get("selected_marker") or "")
    for marker in (scene.get("markers") or [])[:64]:
        if not isinstance(marker, dict):
            continue
        position = marker.get("position") or [0, 0, 0]
        if not isinstance(position, (list, tuple)) or len(position) < 3:
            continue
        px, py, _ = project((_finite_num(position[0], f"marker {marker.get('id')} x"),
                             _finite_num(position[1], f"marker {marker.get('id')} y"),
                             _finite_num(position[2], f"marker {marker.get('id')} z")))
        color = _esc(marker.get("color") or "#2f6fed")
        selected = str(marker.get("id") or "") == selected_marker
        radius = 6.5 if selected else 4.5
        parts.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="{radius}" fill="{color}" stroke="{"#0f172a" if selected else "#ffffff"}" stroke-width="{2.2 if selected else 1.2}"/>')
        label = str(marker.get("label") or marker.get("id") or "")
        if selected and label:
            parts.append(f'<text x="{px + 9:.2f}" y="{py + 4:.2f}" class="mu-marker-label">{_esc(label[:64])}</text>')
    title = _esc(scene.get("title") or "3D mesh field")
    provider = _esc(scene.get("provider") or "")
    units = scene.get("units") or {}
    field_label = _esc((field or {}).get("label") or "field")
    legend = ""
    if values:
        x = L
        for i in range(6):
            color = _field_color(i / 5.0)
            legend += f'<rect x="{x + i * 22}" y="{T - 18}" width="22" height="10" fill="{color}"/>'
        legend += f'<text x="{x + 138}" y="{T - 9}" class="mu-legend">{field_label} {_fmt(fmin)}–{_fmt(fmax)} {(field or {}).get("unit") or ""}</text>'
    note = _esc(f"static mesh poster · {tc} triangles · {provider} · {scene.get('source') or ''}")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{title}" viewBox="0 0 {W} {H}" width="{W}" height="{H}" data-mu-schema="{MESH_SCHEMA}">'
        '<style>.mu-tick{font:10.5px ui-sans-serif,system-ui,sans-serif;fill:#6b7280}.mu-legend{font:11px ui-sans-serif,system-ui,sans-serif;fill:#334155}.mu-axis{font:11px ui-sans-serif,system-ui,sans-serif;fill:#475569}.mu-marker-label{font:11px ui-monospace,monospace;fill:#0f172a;paint-order:stroke;stroke:#ffffff;stroke-width:3px}.mu-note{font:10.5px ui-monospace,monospace;fill:#64748b}</style>'
        + "".join(parts) +
        f'<text x="{L}" y="24" font-size="16" font-weight="650" fill="#0f172a">{title}</text>'
        f'<text x="{L}" y="40" font-size="11" fill="#64748b">{_esc(scene.get("subtitle") or "")}</text>'
        f'<g>{legend}</g>'
        f'<text x="{L}" y="{H - 26}" class="mu-axis">x: {_esc(units.get("x") or "mm")} · y: {_esc(units.get("y") or "mm")} · z: {_esc(units.get("z") or "mm")}</text>'
        f'<text x="{L}" y="{H - 10}" class="mu-note">{note}</text>'
        f'<text x="{W - R}" y="{H - 10}" text-anchor="end" class="mu-note">saved poster · no kernel required</text>'
        '</svg>'
    )
    if len(svg.encode("utf-8")) > MAX_SVG_BYTES:
        raise ValueError("static mesh SVG exceeds the bounded output size")
    lowered = svg.lower()
    if "<script" in lowered or "javascript:" in lowered or "<foreignobject" in lowered:
        raise ValueError("static mesh SVG contains unsafe content")
    return svg

def _plot_path(values, x0, y0, width, height, lo, hi):
    if not values or not hi > lo:
        return ""
    last = max(1, len(values) - 1)
    return " ".join(
        ("M" if i == 0 else "L") + f"{x0 + width * i / last:.2f},{y0 + height * (1 - (v - lo) / (hi - lo)):.2f}"
        for i, v in enumerate(values)
    )


def _mini_plots(trail_rows):
    """Actual data plots from the same compact buffers, not decorations."""
    if len(trail_rows) < 2:
        return ""
    count = min(len(row["points"]) for row in trail_rows)
    if count < 2:
        return ""
    z_rows = [[row["points"][i][2] for i in range(count)] for row in trail_rows[:2]]
    z_all = [v for values in z_rows for v in values]
    z_lo, z_hi = min(z_all), max(z_all)
    if not z_hi > z_lo:
        z_hi = z_lo + 1
    separation = []
    for i in range(count):
        a, b = trail_rows[0]["points"][i], trail_rows[1]["points"][i]
        separation.append(max(1e-12, math.sqrt(sum((a[j] - b[j]) ** 2 for j in range(3)))))
    logs = [math.log10(value) for value in separation]
    log_lo, log_hi = min(logs), max(logs)
    if not log_hi > log_lo:
        log_hi = log_lo + 1
    x0, y0, width = W - 360, H - 246, 320
    plot_h = 72
    parts = [
        f'<rect x="{x0 - 12}" y="{y0 - 22}" width="{width + 24}" height="190" rx="7" fill="#ffffff" fill-opacity="0.93" stroke="#dbe3ee"/>',
        f'<text x="{x0}" y="{y0 - 7}" class="mu-legend">z(t) · both trails</text>',
    ]
    for row, values in zip(trail_rows[:2], z_rows):
        path = _plot_path(values, x0, y0, width, plot_h, z_lo, z_hi)
        parts.append(f'<path d="{path}" fill="none" stroke="{_esc(row["color"])}" stroke-width="1.35" opacity="0.9"/>')
    sep_y = y0 + plot_h + 40
    parts += [
        f'<text x="{x0}" y="{sep_y - 8}" class="mu-legend">separation |Δ(t)| · log₁₀ · final {_fmt(separation[-1])}</text>',
        f'<path d="{_plot_path(logs, x0, sep_y, width, plot_h, log_lo, log_hi)}" fill="none" stroke="#7c3aed" stroke-width="1.5"/>',
        f'<text x="{x0}" y="{sep_y + plot_h + 13}" class="mu-note">t → {count} samples · log₁₀ range {log_lo:.1f} to {log_hi:.1f}</text>',
    ]
    return "".join(parts)


def trajectory_svg(scene: dict) -> str:
    """Return one bounded, script-free SVG for a trajectory scene."""
    if isinstance(scene, dict) and scene.get("schema") == MESH_SCHEMA:
        return _mesh_svg(scene)
    if not isinstance(scene, dict) or scene.get("schema") != SCHEMA:
        raise ValueError(f"expected a {SCHEMA} or {MESH_SCHEMA} scene")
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
    parts.append(_mini_plots(trail_rows))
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
        '.mu-axis{font:11px ui-sans-serif,system-ui,sans-serif;fill:#475569}.mu-marker-label{font:11px ui-monospace,monospace;fill:#0f172a;paint-order:stroke;stroke:#ffffff;stroke-width:3px}'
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
    kind = "3D mesh field" if scene.get("schema") == MESH_SCHEMA else "3D trajectory"
    bundle = {"image/svg+xml": svg, "text/plain": f"{kind}: {scene.get('title') or ''}\n"}
    if include_png:
        png = png_bytes(svg)
        if png:
            bundle["image/png"] = base64.b64encode(png).decode("ascii")
    return bundle


def scene_text(scene: dict) -> str:
    return json.dumps(scene, indent=2, sort_keys=True)
