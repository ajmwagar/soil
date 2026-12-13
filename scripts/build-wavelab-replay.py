#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Build one self-contained HTML replay from the shipped module and scene.

The resulting file contains the typed scene and the fixed renderer module. It
needs no kernel, no Jupyter server and no network fetch to replay/scrub the
animation; opening the file in a WebGPU browser is sufficient.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
html,body{{margin:0;background:#eef2f7;color:#0f172a;font:14px/1.45 ui-sans-serif,system-ui}}
main{{max-width:1180px;margin:18px auto;padding:0 14px}}
.note{{color:#475569;font-size:12px;margin:8px 2px 12px}}
.mu-wavelab{{height:auto}}
</style></head>
<body><main><div id="root"></div><p class="note">{note}</p></main>
<script type="application/json" id="wl-scene">{scene}</script>
<script type="module">
{module}
const scene = JSON.parse(document.getElementById('wl-scene').textContent);
window.wavelab = await mount(document.getElementById('root'), scene, {{autoplay: true}});
window.wavelabEvidence = window.wavelab.evidence();
</script>
</body></html>
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", default="artifacts/wavelab-animation-1212/wavelab_scene.json")
    parser.add_argument("--module", default="integrations/jupyter/mu_wavelab_animation.js")
    parser.add_argument("--output", default="artifacts/wavelab-animation-1212/wavelab_replay.html")
    args = parser.parse_args()
    scene = json.loads(Path(args.scene).read_text(encoding="utf-8"))
    source = Path(args.module).read_text(encoding="utf-8")
    # The replay is a classic inline module. Drop the anywidget default export
    # (the whole trailing object) and keep the named mount/normalize functions.
    source = re.sub(r"\nexport default\s*\{.*\Z", "\n", source, flags=re.DOTALL)
    source = re.sub(r"^export\s+(?=(?:async\s+)?(?:function|const|class|let|var))", "", source, flags=re.MULTILINE)
    source = re.sub(r"^export\s+", "", source, flags=re.MULTILINE)
    if scene.get("model"):
        model = scene["model"]
        playback = scene.get("playback", {})
        note = (
            f"{scene.get('title','WaveLab animation')} · {scene.get('provider','')} · "
            f"{model.get('kind','analytic')} · {len(model.get('sources', []))} sources · "
            f"{playback.get('fps', 60)} fps · {model.get('time', {}).get('duration_s', 2)} s · "
            "compact analytic parameters embedded; fixed WGSL fragment evaluation; "
            "WebGPU feature-detected with Canvas2D fallback; no kernel required."
        )
    else:
        note = (
            f"{scene.get('title','WaveLab animation')} · {scene.get('provider','')} · "
            f"{scene['grid']['nx']}×{scene['grid']['ny']} × {len(scene['frames'])} frames · "
            "typed scene embedded; WebGPU feature-detected with Canvas2D fallback; no kernel required."
        )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(HTML.format(
        title=scene.get("title", "WaveLab animation"),
        note=note,
        scene=json.dumps(scene, separators=(",", ":")),
        module=source,
    ), encoding="utf-8")
    print(json.dumps({"ok": True, "output": str(output), "bytes": output.stat().st_size}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
