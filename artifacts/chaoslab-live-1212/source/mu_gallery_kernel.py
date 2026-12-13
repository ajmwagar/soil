#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Mu gallery kernel: Soil spec -> versioned Mu/Present Comm renderer.

Besides single ``soil.mu.plot.v1`` cells, this kernel understands one opt-in
pure reactive contract: a cell returning ``soil.mu.reactive.v1`` declares typed
parameters and typed outputs. A renderer parameter event re-executes only that
cell's recorded source after applying the declared ``definition`` values. The
bridge refuses mutating source and never replays a failed or mutating cell.
"""
import base64
import hashlib
import html
import json
import os
import re
import sys
import time

from mu_present import MU_RENDERER_VERSION, MuPresent
from mu_static import mime_bundle
from mu_wavelab_animation_present import MU_WAVELAB_RENDERER_VERSION, MuWaveLabAnimation, validate_scene
from mu_trajectory3d_present import MU_TRAJECTORY3D_RENDERER_VERSION, MuTrajectory3D
from mu_trajectory3d_present import validate_scene as validate_trajectory_scene
from mu_trajectory3d_static import mime_bundle as trajectory_mime_bundle
from loam_image_kernel import ImageResult, execute_image, mutation_command
from kernel_comm import ensure_comm

try:
    from canonical_kernel import (
        Execution, field, parse_sexp, rich_data, soil_string_literal, _wav_data,
    )
except ImportError:  # pragma: no cover
    Execution = field = parse_sexp = rich_data = soil_string_literal = _wav_data = None

try:
    from ipykernel.kernelbase import Kernel
except ImportError:  # pragma: no cover
    raise

IMAGE_ID = os.environ.get("MU_IMAGE_ID", "journals-mu")
SOCKET = os.environ.get("MU_IMAGE_SOCKET", "/home/ajmwagar/tmp/loam-named-1209/loamd.sock")
LOAMD = os.environ.get("LOAMD_BIN", "/tmp/loamd-live")
ACTOR = os.environ.get("MU_IMAGE_ACTOR", "avery@fpl.dev")
TEND_CONTEXT = os.environ.get("TEND_CONTEXT", "").strip()
TEND_CONTEXT_HOST = os.environ.get("TEND_CONTEXT_HOST", "").strip()
TEND_WORKSPACE_HOST = os.environ.get("TEND_WORKSPACE_HOST", "").strip()
TEND_CONTEXT_VERSION = os.environ.get("TEND_CONTEXT_VERSION", "1.0.0")
LIBRARY_VERSION = os.environ.get("MU_LIBRARY_VERSION", "2.0.0")

REACTIVE_SCHEMA = "soil.mu.reactive.v1"
MAX_PARAMETERS = 12
MAX_OUTPUTS = 12
MAX_TEXT_VALUE = 512
PARAM_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_/.-]*$")
PARAM_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")

ERROR_NAMES = {
    "timeout": "MuGalleryTimeout",
    "output-limit": "MuGalleryOutputLimit",
    "runtime-lost": "MuGalleryLost",
    "runtime-exit": "MuGalleryLost",
    "protocol": "MuGalleryProtocolError",
    "mutation-denied": "MuGalleryDenied",
    "stale-session": "MuGalleryStaleSession",
    "package-context": "MuGalleryPackageContextError",
}


class MuImageFailure(RuntimeError):
    def __init__(self, result):
        super().__init__(result.error or "Mu image command failed")
        self.kind = result.kind


def _result_text(raw):
    if not isinstance(raw, dict):
        return None
    result = raw.get("result")
    if not isinstance(result, dict):
        return None
    value = result.get("result")
    return value if isinstance(value, str) else None


def _html_table(columns, rows):
    head = "".join("<th>%s</th>" % html.escape(str(column)) for column in columns)
    body = []
    for row in rows[:300]:
        body.append("<tr>%s</tr>" % "".join(
            "<td>%s</td>" % html.escape("" if value is None else str(value))
            for value in row
        ))
    return ("<table><caption>%d typed rows%s</caption><thead><tr>%s</tr></thead><tbody>%s</tbody></table>"
            % (len(rows), " (first 300 shown)" if len(rows) > 300 else "", head, "".join(body)))


def _audio_mime(output):
    encoded = output.get("data")
    if not isinstance(encoded, str) or len(encoded) > 12 * 1024 * 1024:
        raise ValueError("audio payload is missing or too large")
    raw = base64.b64decode(encoded, validate=True)
    data = {}
    if _wav_data is not None:
        _wav_data(raw, data, output.get("rate"), output.get("channels"), output.get("bits"))
    else:  # pragma: no cover - canonical kernel is the normal import path
        data["audio/wav"] = encoded
    return data


def _number(control, value):
    if isinstance(value, bool):
        raise ValueError("boolean is not a numeric parameter")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError("parameter must be finite")
    minimum, maximum = control.get("min"), control.get("max")
    if isinstance(minimum, (int, float)) and number < minimum:
        raise ValueError("parameter is below its declared minimum")
    if isinstance(maximum, (int, float)) and number > maximum:
        raise ValueError("parameter is above its declared maximum")
    original = control.get("value")
    if isinstance(original, int) and number.is_integer():
        return int(number)
    return number


def _coerce(control, value):
    kind = control.get("kind", "number")
    if kind in ("number", "range"):
        return _number(control, value)
    if kind == "text":
        text = str(value)
        if len(text) > MAX_TEXT_VALUE:
            raise ValueError("text parameter is too long")
        return text
    raise ValueError("unsupported control kind %r" % kind)


def _soil_literal(value):
    if isinstance(value, bool):
        return "#t" if value else "#f"
    if isinstance(value, (int, float)):
        return repr(value)
    if soil_string_literal is not None:
        return soil_string_literal(str(value))
    return json.dumps(str(value))


class MuGalleryKernel(Kernel):
    implementation = "soil-mu-gallery"
    implementation_version = "0.4.1"
    language = "soil"
    language_version = "0.1"
    language_info = {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil",
                     "codemirror_mode": {"name": "Common Lisp", "mime": "text/x-common-lisp"}}
    banner = "Soil Mu gallery · typed Present Comm renderer + opt-in pure reactive cells"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ensure_comm(self)
        self._reactive_cells = {}

    def _ensure(self):
        if getattr(self, "_library_ready", False):
            return
        if not TEND_CONTEXT:
            raise MuImageFailure(ImageResult(
                False, kind="package-context",
                error=("this kernel has no Tend package context. Set TEND_CONTEXT "
                       "to the resolved tend.context.soil for the Journals "
                       "workspace. No notebook helper or absolute library load is used.")))
        result = execute_image('(load (value (fs/read "%s")))' % TEND_CONTEXT.replace('"', '\"'),
                               image_id=IMAGE_ID, actor=ACTOR, socket=SOCKET,
                               loamd=LOAMD, allow_mutation=False, timeout=90)
        if not result.ok:
            raise MuImageFailure(result)
        context_text = _result_text(result.data) or ""
        if not context_text.lstrip().startswith("(ok"):
            raise MuImageFailure(ImageResult(
                False, kind="package-context",
                error="Tend package context did not report structured success: "
                      + context_text[:800]))
        # The loader receipt is not the package version probe. Verify the
        # receipt shape/digest first, then require a separate two-version list.
        # Comparing the receipt itself to "2.0.0"/"1.0.0" was the P0 bug.
        if ':schema "tend.context.v1"' not in context_text:
            raise MuImageFailure(ImageResult(
                False, kind="package-context",
                error="Tend loader returned success without tend.context.v1: "
                      + context_text[:800]))
        version = execute_image("(list (mu/version) (journals-runtime:version))",
                                image_id=IMAGE_ID, actor=ACTOR, socket=SOCKET,
                                loamd=LOAMD, allow_mutation=False, timeout=30)
        if not version.ok:
            raise MuImageFailure(ImageResult(
                False, kind="stale-session",
                error=("the loaded package context does not expose Mu and "
                       "journals-runtime versions; restart the kernel to reacquire "
                       "the resolved Tend context. No cell was replayed. "
                       + (version.error or ""))))
        text = _result_text(version.data) or ""
        versions = re.findall(r'"([0-9][^"]*)"', text)
        if text.lstrip().startswith("(ok") or len(versions) < 2:
            raise MuImageFailure(ImageResult(
                False, kind="stale-session",
                error=("the package-version probe returned a loader/context result "
                       "instead of versions; the image/context is stale or the "
                       "wrong image is bound. Loader receipt: "
                       + context_text.strip()[:500] + "; probe: " + text.strip()[:500])))
        if versions[0] != LIBRARY_VERSION or versions[1] != TEND_CONTEXT_VERSION:
            raise MuImageFailure(ImageResult(
                False, kind="stale-session",
                error=(f"loaded package versions {versions[0]!r}/{versions[1]!r} "
                       f"do not match Mu {LIBRARY_VERSION!r} / context {TEND_CONTEXT_VERSION!r}. "
                       "Use the matching kernel/image/context; do not bypass digest "
                       "verification. Restart this kernel after updating the context.")))
        self._library_ready = True

    @staticmethod
    def _rich_data(raw):
        """Render a typed non-plot soil result through the canonical Present MIME map."""
        if not (rich_data and isinstance(raw, dict)):
            return None
        text = _result_text(raw)
        if text is None:
            return None
        try:
            value = parse_sexp(text)
            if field(value, ":type") != "repl-result":
                return None
            descriptor = field(value, ":presentation")
            execution = Execution(True, text=field(value, ":text"), presentation=descriptor)
            return rich_data(execution)
        except Exception:
            return None

    def _display(self, display_id, data, metadata, update=False):
        self.send_response(self.iopub_socket, "update_display_data" if update else "display_data", {
            "data": data,
            "metadata": metadata,
            "transient": {"display_id": display_id},
        })

    def _plot_data(self, spec, model_id=None):
        """Typed live view plus the standard cold-reopen MIME fallback.

        The application/json spec remains the canonical payload; SVG/PNG/text
        are deterministic exports of that same spec, never a second evaluator or
        renderer. A missing widget model still leaves a visible saved plot.
        """
        typed = dict(spec)
        model_id = model_id or typed.pop("_model_id", None)
        # Keep the typed spec in the output without making JupyterLab choose its
        # JSON tree renderer over the cold-reopen static view.
        data = {"application/vnd.mu.present.v1+json": typed}
        try:
            data.update(mime_bundle(typed))
        except Exception as error:
            data["text/plain"] = (
                f"Mu {typed.get('kind', 'plot')}: {typed.get('title', '')}\n"
                f"typed spec retained; static fallback unavailable: {error}"
            )
        if model_id:
            data["application/vnd.jupyter.widget-view+json"] = {
                "model_id": model_id, "version_major": 2, "version_minor": 0,
            }
        return data

    def _animation_data(self, scene, model_id, metadata):
        cached = scene.get("cached-replay") or ""
        link = ""
        if cached:
            link = ('<p><a href="%s">Open cached kernel-free replay</a></p>' % html.escape(str(cached)))
        return {
            "application/vnd.jupyter.widget-view+json": {
                "model_id": model_id, "version_major": 2, "version_minor": 0,
            },
            "text/html": ('<div class="mu-wavelab-live"><strong>Live WaveLab scene</strong>'
                          '<p>Parameters below recompute through the existing Loam image. '
                          'The cached replay remains playable when the kernel is stopped.</p>%s</div>' % link),
            "text/plain": "Live WaveLab animation · parameters recompute through the existing Loam image",
            "application/json": {"schema": scene.get("schema"), "model": scene.get("model"), "cached-replay": cached},
        }

    def _trajectory_data(self, scene, model_id, metadata):
        # Ship the typed scene and deterministic SVG/PNG/text fallback beside the
        # widget. The saved output remains the last-good scene if the widget
        # model or kernel is absent on reopen.
        data = {"application/vnd.mu.trajectory3d.v1+json": scene}
        try:
            data.update(trajectory_mime_bundle(scene))
        except Exception as error:  # noqa: BLE001 - fallback failure is visible
            data["text/plain"] = (
                "Live soil.trajectory3d.scene.v1 trajectory\n"
                f"static fallback unavailable: {error}"
            )
        data["application/vnd.jupyter.widget-view+json"] = {
            "model_id": model_id, "version_major": 2, "version_minor": 0,
        }
        data["text/html"] = ('<div class="mu-traj3d-live"><strong>Live Lorenz trajectory scene</strong>'
                             '<p>σ, ρ, β and initial Δx controls recompute through the host-owned '
                             'Loam trajectory bridge. The saved SVG/PNG and typed scene are the '
                             'last-good fallback when the kernel is stopped.</p></div>')
        data["text/plain"] = (
            "ChaosLab Live · twin Lorenz trails\n"
            "schema: soil.trajectory3d.scene.v1\n"
            f"trails: {len(scene.get('trails') or [])} × {int((scene.get('trails') or [{}])[0].get('point-count', 0))} points\n"
            f"rho={scene.get('parameters', {}).get('rho')} final separation="
            f"{scene.get('probe', {}).get('final_separation')}\n"
            "static fallback saved; cached replay: workbench/chaoslab-live-1212/lorenz_trajectory_replay.html"
        )
        return data

    @staticmethod
    def _valid_reactive(bundle):
        if not isinstance(bundle, dict) or bundle.get("schema") != REACTIVE_SCHEMA:
            return False
        parameters = bundle.get("parameters")
        outputs = bundle.get("outputs")
        if not isinstance(parameters, list) or len(parameters) > MAX_PARAMETERS:
            return False
        if not isinstance(outputs, list) or not outputs or len(outputs) > MAX_OUTPUTS:
            return False
        seen = set()
        for control in parameters:
            if not isinstance(control, dict) or not PARAM_ID_RE.match(str(control.get("id", ""))):
                return False
            if str(control["id"]) in seen:
                return False
            seen.add(str(control["id"]))
            definition = control.get("definition")
            if definition is not None and not PARAM_NAME_RE.match(str(definition)):
                return False
            if control.get("kind", "number") not in ("number", "range", "text"):
                return False
        for output in outputs:
            if not isinstance(output, dict) or not PARAM_ID_RE.match(str(output.get("id", ""))):
                return False
            if output.get("kind", "plot") not in ("plot", "table", "audio", "animation", "trajectory3d"):
                return False
        return True

    def _render_reactive(self, source, bundle, silent):
        if not self._valid_reactive(bundle):
            raise ValueError("invalid soil.mu.reactive.v1 bundle")
        key = hashlib.sha256(source.encode()).hexdigest()[:16]
        context = {
            "source": source, "key": key, "parameters": bundle["parameters"],
            "outputs": bundle["outputs"], "widgets": {}, "display_ids": {},
            "started": time.monotonic(), "runs": 0,
            "latest_request_id": -1, "last_applied_request_id": -1,
        }
        self._reactive_cells[key] = context
        if not silent:
            self._apply_bundle(context, bundle, initial=True)

    def _output_display_id(self, context, output_id):
        return "mu-reactive-%s-%s" % (context["key"], output_id)

    def _apply_bundle(self, context, bundle, initial=False):
        request_id = bundle.get("reactive_request_id")
        if isinstance(request_id, (int, float)) and int(request_id) < context.get("last_applied_request_id", -1):
            return
        parameters = bundle["parameters"]
        outputs = bundle["outputs"]
        context["parameters"] = parameters
        context["outputs"] = outputs
        controls = [dict(parameter) for parameter in parameters]
        first_plot = True
        for output in outputs:
            output_id = str(output["id"])
            kind = output.get("kind")
            display_id = context["display_ids"].setdefault(
                output_id, self._output_display_id(context, output_id))
            metadata = {
                "mu": {
                    "renderer": "present-comm", "version": MU_RENDERER_VERSION,
                    "schema": REACTIVE_SCHEMA, "output": output_id,
                    "source_sha256": hashlib.sha256(context["source"].encode()).hexdigest(),
                    "reactive": True,
                }
            }
            if kind == "plot":
                spec = output.get("spec")
                if isinstance(spec, str):
                    spec = json.loads(spec)
                if not isinstance(spec, dict) or spec.get("schema") != "soil.mu.plot.v1":
                    raise ValueError("plot output %s has no soil.mu.plot.v1 spec" % output_id)
                spec = dict(spec)
                if first_plot:
                    spec["controls"] = controls
                    first_plot = False
                widget = context["widgets"].get(output_id)
                if widget is None:
                    widget = MuPresent(spec=spec)
                    context["widgets"][output_id] = widget
                    widget.observe(lambda change, ctx=context: self._reactive_event(ctx, change.get("new")),
                                   names="last_event")
                    model_id = widget.model_id
                else:
                    widget.spec = spec
                    model_id = widget.model_id
                self._display(display_id, self._plot_data(spec, model_id), metadata,
                              update=not initial)
            elif kind == "animation":
                scene = output.get("spec")
                if isinstance(scene, str):
                    scene = json.loads(scene)
                if not isinstance(scene, dict) or scene.get("schema") != "soil.field.scalar.animation.v1":
                    raise ValueError("animation output %s has no soil.field.scalar.animation.v1 scene" % output_id)
                scene = dict(scene)
                if "reactive_request_id" in bundle:
                    scene["reactive_request_id"] = bundle["reactive_request_id"]
                if isinstance(bundle.get("reactive_timing"), dict):
                    scene["reactive_timing"] = bundle["reactive_timing"]
                validate_scene(scene)
                if first_plot:
                    scene["controls"] = controls
                    first_plot = False
                widget = context["widgets"].get(output_id)
                if widget is None:
                    widget = MuWaveLabAnimation(scene=scene)
                    context["widgets"][output_id] = widget
                    widget.observe(lambda change, ctx=context: self._reactive_event(ctx, change.get("new")),
                                   names="last_event")
                    model_id = widget.model_id
                else:
                    widget.scene = scene
                    model_id = widget.model_id
                metadata["mu"].update({"renderer": "wavelab-webgpu",
                                       "version": MU_WAVELAB_RENDERER_VERSION,
                                       "contract": "soil.field.scalar.animation.v1"})
                if initial:
                    self._display(display_id, self._animation_data(scene, model_id, metadata), metadata)
            elif kind == "trajectory3d":
                scene = output.get("spec")
                if isinstance(scene, str):
                    scene = json.loads(scene)
                if not isinstance(scene, dict) or scene.get("schema") != "soil.trajectory3d.scene.v1":
                    raise ValueError("trajectory output %s has no soil.trajectory3d.scene.v1 scene" % output_id)
                scene = dict(scene)
                if "reactive_request_id" in bundle:
                    scene["reactive_request_id"] = bundle["reactive_request_id"]
                if isinstance(bundle.get("reactive_timing"), dict):
                    scene["reactive_timing"] = bundle["reactive_timing"]
                validate_trajectory_scene(scene)
                if first_plot:
                    scene["controls"] = controls
                    first_plot = False
                widget = context["widgets"].get(output_id)
                if widget is None:
                    widget = MuTrajectory3D(scene=scene)
                    context["widgets"][output_id] = widget
                    widget.observe(lambda change, ctx=context: self._reactive_event(ctx, change.get("new")),
                                   names="last_event")
                    model_id = widget.model_id
                else:
                    widget.replace_scene(scene)
                    model_id = widget.model_id
                metadata["mu"].update({"renderer": "trajectory3d",
                                       "version": MU_TRAJECTORY3D_RENDERER_VERSION,
                                       "contract": "soil.trajectory3d.scene.v1"})
                if initial:
                    self._display(display_id, self._trajectory_data(scene, model_id, metadata), metadata)
            elif kind == "table":
                columns = output.get("columns") or []
                rows = output.get("rows") or []
                if not isinstance(columns, list) or not isinstance(rows, list):
                    raise ValueError("table output %s is not typed rows" % output_id)
                data = {
                    "text/html": _html_table(columns, rows),
                    "text/plain": "%d typed rows" % len(rows),
                }
                self._display(display_id, data, metadata, update=not initial)
            elif kind == "audio":
                data = _audio_mime(output)
                self._display(display_id, data, metadata, update=not initial)
            else:
                raise ValueError("unsupported reactive output kind %r" % kind)
        if isinstance(request_id, (int, float)):
            context["last_applied_request_id"] = max(context.get("last_applied_request_id", -1), int(request_id))
        for output_id, widget in context["widgets"].items():
            widget.status = "ready"
            widget.send_state()
        stale_id = context.get("stale_display_id")
        if stale_id:
            self._display(stale_id, {"text/plain": "", "text/html": ""},
                          {"mu": {"reactive": True, "stale": False}}, update=True)

    def _mark_reactive_error(self, context, message):
        """Report a failed parameter update without destroying the last good view."""
        detail = str(message)[:1000]
        # Keep every successful spec and static fallback. The status is explicit
        # and visible, but the last-good plot remains available for cold reopen
        # and the next successful recompute.
        for output_id, widget in context["widgets"].items():
            widget.status = "stale: " + detail
            widget.send_state()
        stale_id = "mu-stale-%s" % context["key"]
        context["stale_display_id"] = stale_id
        self._display(stale_id, {
            "text/plain": "Stale last-good output: " + detail,
            "text/html": "<div class=\"mu-stale-note\" role=\"status\"><strong>Stale last-good output</strong> "
                         "(recompute failed): <code>%s</code>. The previous successful plot was kept; "
                         "the failed cell was not replayed.</div>" % html.escape(detail),
        }, {"mu": {"reactive": True, "stale": True}})

    def _reactive_event(self, context, event):
        if not isinstance(event, dict) or event.get("kind") != "parameter":
            return
        if event.get("phase") == "input":
            return
        request_id = event.get("request_id")
        if isinstance(request_id, bool) or not isinstance(request_id, (int, float)):
            request_id = None
        else:
            request_id = int(request_id)
            if request_id < context.get("latest_request_id", -1):
                return
            context["latest_request_id"] = max(context.get("latest_request_id", -1), request_id)
        started = time.monotonic()
        parameter_id = str(event.get("parameter", ""))
        control = next((item for item in context["parameters"]
                        if str(item.get("id")) == parameter_id), None)
        if control is None:
            return
        try:
            value = _coerce(control, event.get("value"))
        except (TypeError, ValueError) as error:
            self._mark_reactive_error(context, "invalid parameter %s: %s" % (parameter_id, error))
            return
        if control.get("value") == value:
            return
        for item in context["parameters"]:
            if str(item.get("id")) == parameter_id:
                item["value"] = value
        source = context["source"]
        if mutation_command(source):
            self._mark_reactive_error(
                context, "reactive source is mutating; it will not be replayed")
            return
        definitions = []
        for item in context["parameters"]:
            definition = item.get("definition")
            if definition:
                if not PARAM_NAME_RE.match(str(definition)):
                    self._mark_reactive_error(context, "invalid parameter definition")
                    return
                definitions.append("(defun %s () %s)" % (definition, _soil_literal(item.get("value"))))
        program = "\n".join(definitions + [source])
        context["runs"] += 1
        result = execute_image(program, image_id=IMAGE_ID, actor=ACTOR, socket=SOCKET,
                               loamd=LOAMD, allow_mutation=False, timeout=30)
        if not result.ok:
            self._mark_reactive_error(context, result.error or result.kind or "execution failed")
            return
        text = _result_text(result.data)
        try:
            bundle = json.loads(text) if isinstance(text, str) else None
        except ValueError:
            bundle = None
        if not self._valid_reactive(bundle):
            self._mark_reactive_error(context, "reactive cell did not return its bundle")
            return
        bundle = dict(bundle)
        if request_id is not None:
            bundle["reactive_request_id"] = request_id
        finished = time.monotonic()
        bundle["reactive_timing"] = {
            "request_id": request_id,
            "event_ts": event.get("ts"),
            "sent_at": event.get("sent_at"),
            "kernel_start_ms": round(started * 1000, 3),
            "kernel_end_ms": round(finished * 1000, 3),
            "compute_ms": round((finished - started) * 1000, 3),
        }
        self._apply_bundle(context, bundle, initial=False)

    def do_execute(self, code, silent, store_history=True, user_expressions=None, allow_stdin=False, **_):
        source = code.strip()
        try:
            self._ensure()
            result = execute_image(source, image_id=IMAGE_ID, actor=ACTOR, socket=SOCKET,
                                   loamd=LOAMD, allow_mutation=False, timeout=30)
            if not result.ok:
                raise MuImageFailure(result)
            raw = result.data
            text = _result_text(raw)
            candidate = None
            if isinstance(text, str):
                try:
                    candidate = json.loads(text)
                except ValueError:
                    candidate = None
            source_sha256 = hashlib.sha256(source.encode()).hexdigest()
            if isinstance(candidate, dict) and candidate.get("schema") == REACTIVE_SCHEMA:
                self._render_reactive(source, candidate, silent)
            elif isinstance(candidate, dict) and candidate.get("schema") == "soil.mu.plot.v1":
                widget = MuPresent(spec=candidate)
                self._mu_widget = widget
                if not silent:
                    spec = dict(candidate)
                    spec["_model_id"] = widget.model_id
                    self._display("mu-plot-" + source_sha256[:16], self._plot_data(spec), {
                        "mu": {"renderer": "present-comm", "version": MU_RENDERER_VERSION,
                               "source_sha256": source_sha256},
                    })
            else:
                rich = self._rich_data(raw)
                if rich is None:
                    plain = text if isinstance(text, str) else json.dumps(raw, sort_keys=True)
                    rich = {"text/plain": plain, "application/json": raw}
                if not silent:
                    self.send_response(self.iopub_socket, "execute_result", {
                        "execution_count": self.execution_count,
                        "data": rich,
                        "metadata": {"mu": {"renderer": "present-comm",
                                            "version": MU_RENDERER_VERSION,
                                            "source_sha256": source_sha256}},
                    })
            return {"status": "ok", "execution_count": self.execution_count,
                    "payload": [], "user_expressions": {}}
        except MuImageFailure as error:
            name = ERROR_NAMES.get(error.kind, "MuGalleryError")
            return self._fail(name, str(error), silent)
        except Exception as error:
            return self._fail("MuGalleryError", str(error), silent)

    def _fail(self, ename, evalue, silent):
        if not silent:
            self.send_response(self.iopub_socket, "error",
                               {"ename": ename, "evalue": evalue, "traceback": [evalue]})
        return {"status": "error", "execution_count": self.execution_count,
                "ename": ename, "evalue": evalue, "traceback": [evalue]}

    def do_is_complete(self, code):
        return {"status": "complete"}


if __name__ == "__main__":
    from ipykernel.kernelapp import IPKernelApp
    IPKernelApp.launch_instance(kernel_class=MuGalleryKernel)
