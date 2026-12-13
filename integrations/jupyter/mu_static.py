# SPDX-License-Identifier: MIT OR Apache-2.0
"""Deterministic, non-interactive fallback for a typed Mu/Present spec.

The live notebook renderer remains ``mu_present.MuPresent`` (the canonical
SVG-first anywidget). This module only produces the standard notebook MIME
fallback that survives a cold reopen when no kernel or widget manager is
attached: ``image/svg+xml``, an optional ``image/png``, and ``text/plain``.
It does not evaluate Soil, query data, or create a second interactive renderer.
"""
from __future__ import annotations

import base64
import html
import json
import math
import os
import shutil
import subprocess

W, H, L, R, T, B = 720, 330, 54, 18, 18, 52
MAX_SVG_BYTES = 1_500_000
MAX_FIELD = 120
COLORS = ("#2f6fed", "#d97706", "#0f766e", "#7c3aed", "#be123c", "#0891b2")

FIELD_STOPS = (
    (0.00, (68, 1, 84)), (0.14, (72, 40, 120)), (0.28, (62, 74, 137)),
    (0.42, (49, 104, 142)), (0.57, (38, 130, 142)), (0.71, (31, 158, 137)),
    (0.85, (53, 183, 121)), (1.00, (253, 231, 37)),
)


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


def _ticks(lo: float, hi: float, count: int):
    if not hi > lo:
        hi = lo + 1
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


def _field_color(t: float) -> str:
    value = max(0.0, min(1.0, _num(t)))
    for index in range(1, len(FIELD_STOPS)):
        at, rgb = FIELD_STOPS[index]
        before, previous = FIELD_STOPS[index - 1]
        if value <= at:
            unit = (value - before) / max(1e-12, at - before)
            return "rgb(%d,%d,%d)" % tuple(
                round(previous[i] + (rgb[i] - previous[i]) * unit) for i in range(3)
            )
    return "rgb(%d,%d,%d)" % FIELD_STOPS[-1][1]


def _series(spec):
    result = []
    for index, item in enumerate(spec.get("series") or []):
        if not isinstance(item, dict):
            continue
        points = []
        for point in item.get("points") or []:
            if isinstance(point, (list, tuple)) and len(point) >= 2:
                x, y = point[0], point[1]
            elif isinstance(point, dict):
                x, y = point.get("x"), point.get("y")
            else:
                continue
            if y is None or y == "":
                continue
            x, y = _num(x, None), _num(y, None)
            if x is None or y is None:
                continue
            points.append((x, y))
        result.append({
            "name": item.get("name") or f"series {index + 1}",
            "color": item.get("color") or COLORS[index % len(COLORS)],
            "kind": str(item.get("kind") or spec.get("kind") or "line").lower(),
            "points": points,
        })
    return result


def _bounds(series, spec):
    xs = [x for item in series for x, _ in item["points"]]
    ys = [y for item in series for _, y in item["points"]]
    if not xs:
        xs, ys = [0.0, 1.0], [0.0, 1.0]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    if x1 == x0:
        x0, x1 = x0 - 0.5, x1 + 0.5
    if y1 == y0:
        y0, y1 = y0 - 0.5, y1 + 0.5
    if str(spec.get("kind", "")).lower() in ("bars", "histogram"):
        y0, y1 = min(y0, 0.0), max(y1, 0.0)
    px, py = (x1 - x0) * 0.03, (y1 - y0) * 0.08
    return {"x0": x0 - px, "x1": x1 + px, "y0": y0 - py, "y1": y1 + py}


def _heatmap_svg(spec):
    field = spec.get("field") or {}
    nx = max(1, min(MAX_FIELD, int(_num(field.get("nx"), 1))))
    ny = max(1, min(MAX_FIELD, int(_num(field.get("ny"), 1))))
    raw_values = field.get("values") if isinstance(field.get("values"), list) else []
    values = []
    for index in range(nx * ny):
        raw = raw_values[index] if index < len(raw_values) else None
        values.append(None if raw is None else _num(raw, None))
    finite = [value for value in values if value is not None]
    z0 = _num(field.get("z-min"), min(finite) if finite else 0.0)
    z1 = _num(field.get("z-max"), max(finite) if finite else 1.0)
    if not z1 > z0:
        z1 = z0 + 1
    x0 = _num(field.get("x0"), 0.0)
    x1 = _num(field.get("x1"), 1.0)
    y0 = _num(field.get("y0"), 0.0)
    y1 = _num(field.get("y1"), 1.0)
    if not x1 > x0:
        x1 = x0 + 1
    if not y1 > y0:
        y1 = y0 + 1
    sx = lambda x: L + (x - x0) / (x1 - x0) * (W - L - R)
    sy = lambda y: T + (1 - (y - y0) / (y1 - y0)) * (H - T - B)
    grid = []
    for y in _ticks(y0, y1, max(4, min(7, int((H - T - B) / 92)))):
        py = sy(y)
        grid.append(f'<line x1="{L}" y1="{py:.2f}" x2="{W - R}" y2="{py:.2f}" stroke="#e7e7ec" stroke-dasharray="2 5"/>')
        grid.append(f'<text x="{L - 8}" y="{py + 3.5:.2f}" text-anchor="end" class="mu-tick">{_esc(_fmt(y))}</text>')
    for x in _ticks(x0, x1, max(4, min(8, int((W - L - R) / 92)))):
        px = sx(x)
        grid.append(f'<text x="{px:.2f}" y="{H - B + 18}" text-anchor="middle" class="mu-tick">{_esc(_fmt(x))}</text>')
    grid.append(f'<line x1="{L}" y1="{H - B}" x2="{W - R}" y2="{H - B}" stroke="#c9c9d1"/>')
    grid.append(f'<line x1="{L}" y1="{T}" x2="{L}" y2="{H - B}" stroke="#c9c9d1"/>')
    grid.append(f'<text x="{L}" y="{H - 8}" class="mu-axis-label">{_esc(spec.get("x-label") or "x")}</text>')
    mid = (T + H - B) / 2
    grid.append(f'<text x="13" y="{mid:.2f}" transform="rotate(-90 13 {mid:.2f})" text-anchor="middle" class="mu-axis-label">{_esc(spec.get("y-label") or "y")}</text>')
    cell_w = (x1 - x0) / nx
    cell_h = (y1 - y0) / ny
    cells = []
    for j in range(ny):
        for i in range(nx):
            value = values[j * nx + i]
            if value is None:
                continue
            left = x0 + i * cell_w
            bottom = y0 + j * cell_h
            x, y = sx(left), sy(bottom + cell_h)
            width = max(0.5, sx(left + cell_w) - x)
            height = max(0.5, sy(bottom) - y)
            t = (value - z0) / (z1 - z0 or 1)
            cells.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{width:.2f}" height="{height:.2f}" fill="{_field_color(t)}"><title>{_esc(_fmt(value))}</title></rect>')
    label = _esc(field.get("z-label") or field.get("unit") or "value")
    bar_x, bar_y, bar_h = W - R - 14, T + 4, max(40, H - T - B - 8)
    bar = [f'<rect x="{bar_x - 2}" y="{bar_y - 2}" width="18" height="{bar_h + 4}" rx="3" fill="#fff" stroke="#e6e6eb"/>']
    for k in range(24):
        y = bar_y + bar_h * k / 24
        bar.append(f'<rect x="{bar_x}" y="{y:.2f}" width="14" height="{bar_h / 24 + 0.5:.2f}" fill="{_field_color(1 - k / 23)}"/>')
    bar.append(f'<text x="{bar_x + 7}" y="{bar_y - 7}" text-anchor="middle" class="mu-tick">{label}</text>')
    bar.append(f'<text x="{bar_x + 7}" y="{bar_y + bar_h + 12}" text-anchor="middle" class="mu-tick">{_esc(_fmt(z0))}</text>')
    bar.append(f'<text x="{bar_x + 7}" y="{bar_y + 8}" text-anchor="middle" class="mu-tick">{_esc(_fmt(z1))}</text>')
    return (
        f'<g class="mu-grid">{"".join(grid)}</g>'
        f'<g class="mu-marks mu-field">{"".join(cells)}</g>'
        f'<g class="mu-colorbar">{"".join(bar)}</g>'
    )


def _series_svg(spec):
    series = _series(spec)
    box = _bounds(series, spec)
    x0, x1, y0, y1 = box["x0"], box["x1"], box["y0"], box["y1"]
    sx = lambda x: L + (x - x0) / (x1 - x0 or 1) * (W - L - R)
    sy = lambda y: T + (1 - (y - y0) / (y1 - y0 or 1)) * (H - T - B)
    grid = []
    for y in _ticks(y0, y1, max(4, min(7, int((H - T - B) / 92)))):
        py = sy(y)
        grid.append(f'<line x1="{L}" y1="{py:.2f}" x2="{W - R}" y2="{py:.2f}" stroke="#e7e7ec" stroke-dasharray="2 5"/>')
        grid.append(f'<text x="{L - 8}" y="{py + 3.5:.2f}" text-anchor="end" class="mu-tick">{_esc(_fmt(y))}</text>')
    for x in _ticks(x0, x1, max(4, min(8, int((W - L - R) / 92)))):
        px = sx(x)
        grid.append(f'<text x="{px:.2f}" y="{H - B + 18}" text-anchor="middle" class="mu-tick">{_esc(_fmt(x))}</text>')
    grid.append(f'<line x1="{L}" y1="{H - B}" x2="{W - R}" y2="{H - B}" stroke="#c9c9d1"/>')
    grid.append(f'<line x1="{L}" y1="{T}" x2="{L}" y2="{H - B}" stroke="#c9c9d1"/>')
    grid.append(f'<text x="{L}" y="{H - 8}" class="mu-axis-label">{_esc(spec.get("x-label") or "x")}</text>')
    mid = (T + H - B) / 2
    grid.append(f'<text x="13" y="{mid:.2f}" transform="rotate(-90 13 {mid:.2f})" text-anchor="middle" class="mu-axis-label">{_esc(spec.get("y-label") or "y")}</text>')
    marks = []
    for item in series:
        color = _esc(item["color"])
        kind = item["kind"]
        points = item["points"]
        if "bar" in kind or "histogram" in kind:
            base = sy(max(y0, min(y1, 0)))
            width = max(2, min(44, (W - L - R) / max(1, len(points)) * 0.62))
            for x, y in points:
                px, py = sx(x), sy(y)
                top, height = min(py, base), max(1, abs(base - py))
                marks.append(f'<rect x="{px - width / 2:.2f}" y="{top:.2f}" width="{width:.2f}" height="{height:.2f}" rx="2" fill="{color}"/>')
        elif "scatter" in kind or "point" in kind:
            for x, y in points:
                marks.append(f'<circle cx="{sx(x):.2f}" cy="{sy(y):.2f}" r="3.4" fill="{color}"/>')
        else:
            path = []
            for index, (x, y) in enumerate(points):
                path.append(f'{"M" if index == 0 else "L"}{sx(x):.2f} {sy(y):.2f}')
            if path:
                marks.append(f'<path d="{"".join(path)}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
    legend = "".join(
        f'<span class="mu-key"><i style="background:{_esc(item["color"])}"></i>{_esc(item["name"])}</span>'
        for item in series
    )
    return f'<g class="mu-grid">{"".join(grid)}</g><g class="mu-marks">{"".join(marks)}</g>' + (
        f'<g class="mu-legend-static">{legend}</g>' if legend else ""
    )


def plot_svg(spec) -> str:
    """Return one bounded, script-free SVG for a ``soil.mu.plot.v1`` spec."""
    if not isinstance(spec, dict) or spec.get("schema") != "soil.mu.plot.v1":
        raise ValueError("expected a soil.mu.plot.v1 spec")
    title = _esc(spec.get("title") or "Mu plot")
    kind = str(spec.get("kind") or "line").lower()
    body = _heatmap_svg(spec) if kind == "heatmap" else _series_svg(spec)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{title}" '
        f'viewBox="0 0 {W} {H}" width="{W}" height="{H}" data-mu-schema="soil.mu.plot.v1" data-mu-kind="{_esc(kind)}">'
        '<style>'
        '.mu-tick{font:10.5px ui-sans-serif,system-ui,sans-serif;fill:#6b7280}'
        '.mu-axis-label{font:10.5px ui-sans-serif,system-ui,sans-serif;fill:#6b7280}'
        '.mu-legend-static{font:11px ui-sans-serif,system-ui,sans-serif;fill:#6b7280}'
        '.mu-key{margin:0 8px}'
        '</style>'
        '<rect width="100%" height="100%" fill="#fbfbfd"/>'
        f'<text x="{L}" y="13" font-size="13" font-weight="600" fill="#1b1b20">{title}</text>'
        f'{body}'
        '</svg>'
    )
    if len(svg.encode("utf-8")) > MAX_SVG_BYTES:
        raise ValueError("static Mu SVG exceeds the bounded output size")
    lowered = svg.lower()
    if "<script" in lowered or "javascript:" in lowered or "<foreignobject" in lowered:
        raise ValueError("static Mu SVG contains unsafe content")
    return svg


def png_bytes(svg: str) -> bytes | None:
    """Convert the static SVG to PNG through the existing rsvg-convert tool."""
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
    if result.returncode != 0 or not result.stdout or len(result.stdout) > 3_500_000:
        return None
    return result.stdout


def mime_bundle(spec: dict, include_png: bool = True) -> dict:
    """Standard notebook fallback MIMEs for a typed Mu spec.

    The typed spec itself and the live widget view are added by the kernel; this
    helper only owns the cold-reopen-safe static representation.
    """
    svg = plot_svg(spec)
    kind = spec.get("kind") or "line"
    series = _series(spec)
    field = spec.get("field") or {}
    if kind == "heatmap":
        summary = "Mu heatmap: %s\nfield %sx%s, values computed in Soil; static last-good output" % (
            spec.get("title") or "", field.get("nx", "?"), field.get("ny", "?"),
        )
    else:
        summary = "Mu %s: %s\nseries: %s\nvalues computed in Soil; static last-good output" % (
            kind, spec.get("title") or "", ", ".join(item["name"] for item in series) or "none",
        )
    data = {
        "image/svg+xml": svg,
        "text/plain": summary,
    }
    png = png_bytes(svg) if include_png else None
    if png:
        data["image/png"] = base64.b64encode(png).decode("ascii")
    return data


def _widget_records(spec: dict, model_id: str | None = None) -> dict:
    """Build the widget model plus its referenced LayoutModel state."""
    from mu_present import MuPresent

    widget = MuPresent(spec=spec)
    state = widget.get_state()
    records = {
        model_id or widget.model_id: {
            "model_module": widget._model_module,
            "model_module_version": widget._model_module_version,
            "model_name": widget._model_name,
            "state": state,
        }
    }
    layout = state.get("layout")
    if isinstance(layout, str) and layout.startswith("IPY_MODEL_"):
        layout_id = layout.removeprefix("IPY_MODEL_")
        records[layout_id] = {
            "model_module": "@jupyter-widgets/base",
            "model_module_version": "2.0.0",
            "model_name": "LayoutModel",
            "state": widget.layout.get_state(),
        }
    return records


def widget_state(spec: dict, model_id: str | None = None) -> dict:
    """Build the Jupyter widget-state record for a saved Mu view.

    This is used by offline notebook materialization. It deliberately imports
    the canonical renderer so saved state carries the same ESM/CSS/version.
    """
    records = _widget_records(spec, model_id)
    return records[model_id or next(iter(records))]


def attach_saved_widget_state(document: dict) -> int:
    """Add missing widget state entries to an executed notebook in place.

    Returns the number of models added. Only outputs whose typed spec is present
    are materialized; arbitrary or stale widget ids are ignored.
    """
    metadata = document.setdefault("metadata", {})
    widgets = metadata.setdefault("widgets", {})
    holder = widgets.setdefault("application/vnd.jupyter.widget-state+json", {
        "version_major": 2, "version_minor": 0, "state": {},
    })
    state = holder.setdefault("state", {})
    added = 0
    for cell in document.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        for output in cell.get("outputs", []):
            data = output.get("data") if isinstance(output, dict) else None
            if not isinstance(data, dict):
                continue
            view = data.get("application/vnd.jupyter.widget-view+json")
            spec = data.get("application/vnd.mu.present.v1+json")
            if spec is None:
                spec = data.get("application/json")
            if not isinstance(view, dict) or not isinstance(spec, dict):
                continue
            if spec.get("schema") != "soil.mu.plot.v1":
                continue
            model_id = view.get("model_id")
            if not model_id:
                continue
            records = _widget_records(spec, model_id)
            for record_id, record in records.items():
                if record_id not in state:
                    state[record_id] = record
                    added += 1
    if not state:
        metadata.pop("widgets", None)
    return added


def _json_dump(path, document):
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":  # pragma: no cover - operator utility
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Attach static Mu fallback and saved widget state to notebooks")
    parser.add_argument("notebooks", nargs="+", type=Path)
    args = parser.parse_args()
    for path in args.notebooks:
        document = json.loads(path.read_text())
        attached = attach_saved_widget_state(document)
        for cell in document.get("cells", []):
            if cell.get("cell_type") != "code":
                continue
            for output in cell.get("outputs", []):
                data = output.get("data") if isinstance(output, dict) else None
                spec = (data.get("application/vnd.mu.present.v1+json")
                        if isinstance(data, dict) else None)
                if spec is None and isinstance(data, dict):
                    spec = data.get("application/json")
                if isinstance(spec, dict) and spec.get("schema") == "soil.mu.plot.v1":
                    data.update(mime_bundle(spec))
        _json_dump(path, document)
        print(f"{path}: saved widget state + {attached} model(s)")
