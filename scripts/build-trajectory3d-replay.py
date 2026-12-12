#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Build one self-contained HTML replay from the shipped 3D module and scene.

The replay embeds the compact typed scene and the fixed renderer module. It needs
no kernel, Jupyter server, network fetch or VFS to orbit/pan/zoom/play/scrub.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
html,body{{margin:0;background:#eef2f7;color:#0f172a;font:14px/1.45 ui-sans-serif,system-ui}}
main{{max-width:1180px;margin:18px auto;padding:0 14px}}
.note{{color:#475569;font-size:12px;margin:8px 2px 12px}}
.mu-traj3d{{height:min(78vh,780px);display:flex;flex-direction:column}}
.mu-traj3d .mt-wrap{{flex:1;min-height:0}}
</style></head>
<body><main><div id="root"></div><p class="note">{note}</p></main>
<script type="application/json" id="mt-scene">{scene}</script>
<script type="module">
{module}
const scene = JSON.parse(document.getElementById('mt-scene').textContent);
window.trajectory3d = await mount(document.getElementById('root'), scene, {{autoplay: true}});
window.trajectory3dEvidence = window.trajectory3d.evidence();
</script>
</body></html>
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", default=str(ROOT / "artifacts/journals-chaoslab-3d-webgpu-1212/lorenz_trajectory_scene.json"))
    parser.add_argument("--module", default=str(ROOT / "integrations/jupyter/mu_trajectory3d.js"))
    parser.add_argument("--output", default=str(ROOT / "artifacts/journals-chaoslab-3d-webgpu-1212/lorenz_trajectory_replay.html"))
    args = parser.parse_args()
    scene = json.loads(Path(args.scene).read_text(encoding="utf-8"))
    source = Path(args.module).read_text(encoding="utf-8")
    source = re.sub(r"^export default\s*\{[^{}]*\{[^{}]*\}[^{}]*\}\s*;\s*$", "", source, flags=re.MULTILINE)
    source = re.sub(r"^export default\s*\{.*?\n\}\s*;\s*$", "", source, flags=re.MULTILINE | re.DOTALL)
    source = re.sub(r"^export\s+", "", source, flags=re.MULTILINE)
    source = re.sub(r"^default\s*\{.*?\n\}\s*;\s*$", "", source, flags=re.MULTILINE | re.DOTALL)
    params = scene.get("parameters") or {}
    note = (
        f"{scene.get('title','3D trajectory')} · {scene.get('provider','')} · "
        f"{len(scene.get('trails', []))} trails · {sum(int(t.get('point-count', 0)) for t in scene.get('trails', []))} points · "
        f"σ={params.get('sigma')} ρ={params.get('rho')} β={params.get('beta')} · "
        "compact float32 buffers embedded; WebGPU feature-detected with WebGL2/Canvas2D fallback; no kernel required."
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(HTML.format(
        title=scene.get("title", "3D trajectory"), note=note,
        scene=json.dumps(scene, separators=(",", ":")), module=source,
    ), encoding="utf-8")
    print(json.dumps({"ok": True, "output": str(output), "bytes": output.stat().st_size}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
