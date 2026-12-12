#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Recompute a typed 3D trajectory scene without substituting Python math.

Two existing execution paths are reused:

* ``browser`` — the warm browser Soil WASM runtime in ``site/repl`` with the
  repository prelude and host-free ``lib/numerics.soil``. The browser evaluates
  the RK4 flow; Python only transcodes the returned xyz arrays.
* ``loam`` — the existing Loam external image bridge (``loamd image eval``).
  This is the native-provider path for hosts where a browser is unavailable.

The bridge is bounded and cancellation-aware. If a recompute fails, it returns
the last-good scene with an explicit stale status instead of fabricating a plot.
No new streaming service or second interpreter is introduced.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LAST_GOOD = ROOT / "artifacts" / "journals-chaoslab-3d-webgpu-1212" / "last_good_scene.json"

try:
    from mu_trajectory3d_present import validate_scene
except ImportError:  # pragma: no cover - optional widget dependency
    validate_scene = None


class ComputeCancelled(RuntimeError):
    """Raised when a caller cancels before a result is committed."""


@dataclass
class ComputeResult:
    ok: bool
    scene: dict | None
    backend: str
    status: str
    elapsed_ms: float
    error: str | None = None
    receipt: dict = field(default_factory=dict)


def lorenz_trails_expression(sigma=10.0, rho=28.0, beta=8 / 3, epsilon=1e-3, dt=0.05, steps=600):
    return f'''(let ((trails (numerics/lorenz-trails (list 1 1 1) {float(epsilon)!r} {float(sigma)!r} {float(rho)!r} {float(beta)!r} {float(dt)!r} {int(steps)})))
  (json-encode
    (list
      (list :schema "soil.trajectory3d.scene.v1")
      (list :provider (numerics/provider))
      (list :model "lorenz-63")
      (list :integrator "classical-rk4")
      (list :parameters (list (list :sigma {float(sigma)!r}) (list :rho {float(rho)!r}) (list :beta {float(beta)!r})
                              (list :epsilon {float(epsilon)!r}) (list :dt {float(dt)!r}) (list :steps {int(steps)})))
      (list :trails (field trails :trails))
      (list :probe (field trails :probe)))))'''


def _decode_soil_result(result: str):
    text = str(result).strip()
    if text.startswith('"') and text.endswith('"'):
        text = json.loads(text)
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end < start:
        raise ValueError("Soil result did not contain a JSON object")
    return json.loads(text[start:end + 1])


def compute_with_loam(expression: str, timeout=120, image_id=None, socket=None, loamd=None, actor=None):
    """Run one expression in an existing Loam image and return (raw, receipt)."""
    from loam_image_kernel import execute_image

    image_id = image_id or os.environ.get("LOAM_IMAGE_ID", "")
    socket = socket or os.environ.get("LOAM_IMAGE_SOCKET", "")
    loamd = loamd or os.environ.get("LOAMD_BIN")
    actor = actor or os.environ.get("LOAM_IMAGE_ACTOR", "avery@fpl.dev")
    if not image_id or not socket:
        raise RuntimeError("Loam backend requires LOAM_IMAGE_ID and LOAM_IMAGE_SOCKET")
    started = time.monotonic()
    result = execute_image(expression, image_id=image_id, actor=actor, socket=socket, loamd=loamd,
                           allow_mutation=False, timeout=timeout)
    if not result.ok:
        raise RuntimeError(result.error or "Loam image evaluation failed")
    data = result.data if isinstance(result.data, dict) else {}
    nested = data.get("result") if isinstance(data, dict) else None
    text = nested.get("result") if isinstance(nested, dict) else None
    if not isinstance(text, str):
        raise RuntimeError("Loam image returned no typed result text")
    raw = _decode_soil_result(text)
    return raw, {
        "backend": "loam-image",
        "image_id": image_id,
        "elapsed_ms": round((time.monotonic() - started) * 1000, 3),
        "timeout_s": timeout,
    }


def _atomic_write(path: Path, document: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(document, separators=(",", ":")) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


class TrajectoryComputeBridge:
    """Bounded recompute with an explicit last-good fallback."""

    def __init__(self, backend="auto", last_good_path=None, browser="chromium", timeout=120.0):
        self.backend = backend
        self.last_good_path = Path(last_good_path or DEFAULT_LAST_GOOD)
        self.browser = browser
        self.timeout = float(timeout)

    def _browser(self, expression):
        with tempfile.NamedTemporaryFile("w", suffix=".soil", delete=False, dir=str(ROOT / "artifacts")) as handle:
            handle.write(expression)
            source = handle.name
        try:
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "soil_browser_eval.py"),
                 "--expression-file", source, "--browser", self.browser, "--timeout", str(self.timeout)],
                cwd=ROOT, capture_output=True, text=True, timeout=self.timeout + 30,
            )
        finally:
            Path(source).unlink(missing_ok=True)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "browser Soil evaluation failed").strip()[:4000])
        receipt = json.loads(proc.stdout)
        return _decode_soil_result(receipt["result"]), receipt

    def compute(self, parameters=None, cancel_event: Event | None = None, backend=None):
        parameters = dict(parameters or {})
        backend = backend or self.backend
        if backend == "auto":
            backend = "browser" if (ROOT / "site/repl/soil_repl_wasm_bg.wasm").is_file() else "loam"
        if cancel_event is not None and cancel_event.is_set():
            return self._stale("cancelled before compute", backend, 0.0)
        expression = lorenz_trails_expression(**{
            key: parameters.get(key, default) for key, default in (
                ("sigma", 10.0), ("rho", 28.0), ("beta", 8 / 3),
                ("epsilon", 1e-3), ("dt", 0.05), ("steps", 600),
            )
        })
        started = time.monotonic()
        try:
            if backend == "loam":
                raw, receipt = compute_with_loam(expression, timeout=self.timeout)
            else:
                raw, receipt = self._browser(expression)
            if cancel_event is not None and cancel_event.is_set():
                raise ComputeCancelled("cancelled after evaluation; result not committed")
            # Lazy import avoids a cycle with the generator while sharing one
            # canonical transcoder and scene contract.
            from importlib import util
            spec = util.spec_from_file_location("generate_lorenz_trajectory_scene", ROOT / "scripts" / "generate-lorenz-trajectory-scene.py")
            module = util.module_from_spec(spec)
            spec.loader.exec_module(module)
            scene = module.encode_scene(raw, receipt)
            scene.setdefault("provenance", {}).setdefault("generation", {})["bridge"] = {
                "backend": backend,
                "status": "fresh",
                "elapsed_ms": round((time.monotonic() - started) * 1000, 3),
            }
            if validate_scene is not None:
                validate_scene(scene)
            _atomic_write(self.last_good_path, scene)
            return ComputeResult(True, scene, backend, "fresh", round((time.monotonic() - started) * 1000, 3), receipt=receipt)
        except Exception as error:  # noqa: BLE001 - failure is a typed result here
            return self._stale(str(error), backend, (time.monotonic() - started) * 1000)

    def _stale(self, error, backend, elapsed_ms):
        scene = None
        if self.last_good_path.is_file():
            try:
                scene = json.loads(self.last_good_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                scene = None
        if scene is not None:
            scene = json.loads(json.dumps(scene))
            scene.setdefault("provenance", {}).setdefault("generation", {})["bridge"] = {
                "backend": backend,
                "status": "stale-last-good",
                "error": error,
                "elapsed_ms": round(elapsed_ms, 3),
            }
        return ComputeResult(False, scene, backend, "stale-last-good" if scene else "failed", round(elapsed_ms, 3), error=error)
