# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contract tests for the Mu WebGPU presenter (no browser required)."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

try:
    from mu_webgpu_present import MU_WEBGPU_RENDERER_VERSION, MuWebGpuPresent
except ImportError as exc:  # pragma: no cover - optional integration deps
    MuWebGpuPresent = None
    IMPORT_ERROR = exc


class MuWebGpuPresentTest(unittest.TestCase):
    @unittest.skipIf(MuWebGpuPresent is None, "anywidget/traitlets not installed")
    def test_typed_contract_is_preserved(self):
        spec = {
            "schema": "soil.mu.plot.v1",
            "kind": "line",
            "title": "signal",
            "series": [{"name": "a", "points": [
                {"x": 0.0, "y": 0.0, "id": "a:0"},
                {"x": 1.0, "y": 1.0, "id": "a:1"},
            ]}],
        }
        widget = MuWebGpuPresent(spec=spec)
        self.assertEqual(widget.renderer_version, MU_WEBGPU_RENDERER_VERSION)
        self.assertEqual(widget.spec["schema"], "soil.mu.plot.v1")
        self.assertEqual(widget.spec["series"][0]["points"][1]["id"], "a:1")
        self.assertEqual(widget.selected, {})
        self.assertEqual(widget.last_event, {})

    def test_esm_has_gpu_and_svg_fallback_paths(self):
        esm = (HERE.parent / "mu_webgpu.js").read_text()
        for marker in ("navigator.gpu", "requestAdapter", "fallbackSvg", "pointermove", "pointerup", "wheel", "keydown", "stroke-dasharray", "prefers-color-scheme", "mu-no-side"):
            self.assertIn(marker, esm)
        self.assertIn("export async function mount", esm)

    def test_stable_id_fallback_is_series_index_based(self):
        # The JS fallback is `<series.name>:<point index>` when a spec has no id.
        esm = (HERE.parent / "mu_webgpu.js").read_text()
        self.assertIn("`${s.name}:${pi}`", esm)

    def test_kernel_selects_webgpu_renderer(self):
        try:
            import mu_gallery_kernel as kernel
            from loam_image_kernel import ImageResult
        except ImportError as exc:  # pragma: no cover
            self.skipTest(f"kernel deps unavailable: {exc}")
        spec = {"schema": "soil.mu.plot.v1", "kind": "line", "title": "t",
                "series": [{"name": "a", "points": [{"x": 0, "y": 0, "id": "a:0"}]}]}
        def fake_execute(source, **kwargs):
            payload = {} if "loam/image load" in source else {"result": {"result": json.dumps(spec)}}
            return ImageResult(True, payload, None)
        instance = object.__new__(kernel.MuGalleryKernel)
        instance._trait_values = {"iopub_socket": None}
        instance.execution_count = 1
        instance.send_response = lambda *args, **kwargs: None
        with mock.patch.object(kernel, "execute_image", fake_execute), mock.patch.object(kernel, "RENDERER", "webgpu"):
            result = instance.do_execute('(mu/function-spec "t" 1 1 2)', silent=False)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(type(instance._mu_widget).__name__, "MuWebGpuPresent")


if __name__ == "__main__":
    unittest.main()
