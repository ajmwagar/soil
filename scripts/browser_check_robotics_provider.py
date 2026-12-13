#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Actual browser captures for the articulated Black Book 2R scene.

This is a standalone browser qualification. It is separate from the deployed
Jupyter notebook and from the Loam IPC call that supplied the FK frames.
"""
from __future__ import annotations

import functools
import http.server
import json
import pathlib
import shutil
import subprocess
import threading

from playwright.sync_api import sync_playwright

HTML = r"""<!doctype html><html><head><meta charset="utf-8">
<style>
html,body{margin:0;background:#07111f;overflow:hidden}#root{width:100vw;height:100vh}
.mt-fullbleed{border:0!important;border-radius:0!important;height:100vh!important;display:block!important;background:#07111f!important}
.mt-fullbleed .mt-head,.mt-fullbleed .mt-parameters,.mt-fullbleed .mt-plots,.mt-fullbleed .mt-controls{display:none!important}
.mt-fullbleed .mt-wrap{height:100vh!important;min-height:0!important;background:#07111f!important}
</style></head><body><div id="root"></div><script type="module">
import { mount } from './mu_trajectory3d.js';
window.events=[];
const scene=await fetch('./scene.json').then(r=>r.json());
window.api=await mount(document.getElementById('root'), scene, {autoplay:false,testHooks:true,onEvent:e=>window.events.push(e)});
document.querySelector('.mu-traj3d')?.classList.add('mt-fullbleed');
window.initial=api.evidence();
window.ready=true;
</script></body></html>"""


def ffmpeg(args: list[str]) -> dict:
    try:
        run = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + args,
                             capture_output=True, text=True, timeout=120)
        return {"ok": run.returncode == 0, "stderr": (run.stderr or "")[-500:]}
    except Exception as error:
        return {"ok": False, "stderr": str(error)}


def main() -> int:
    scene_dir = pathlib.Path(__import__("sys").argv[1]).resolve()
    out_prefix = pathlib.Path(__import__("sys").argv[2]).resolve()
    root = pathlib.Path(__file__).resolve().parents[1]
    shutil.copy2(root / "integrations/jupyter/mu_trajectory3d.js", scene_dir / "mu_trajectory3d.js")
    (scene_dir / "index.html").write_text(HTML, encoding="utf-8")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(scene_dir)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/index.html"
    pose_files = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=[
                "--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan", "--disable-vulkan-surface"])
            try:
                context = browser.new_context(viewport={"width": 1000, "height": 1000}, device_scale_factor=2)
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url, wait_until="load")
                page.wait_for_function("window.ready===true", timeout=30000)
                first = page.evaluate("window.initial")
                if first["scene"]["kind"] != "trajectory":
                    raise SystemExit(f"not a trajectory scene: {first}")
                if not first["scene"].get("articulation"):
                    raise SystemExit(f"scene has no articulation: {first['scene']}")
                if first["scene"]["articulation"]["frames"] < 2:
                    raise SystemExit(f"too few articulation frames: {first['scene']['articulation']}")
                times = [0.0, 0.2, 0.4, 0.6, 0.8, 0.95]
                poses = []
                for index, time in enumerate(times):
                    page.evaluate(f"window.api.setTime({time})")
                    page.wait_for_timeout(140)
                    frame_index = int(round(time * (first["scene"]["articulation"]["frames"] - 1)))
                    state = page.evaluate("""(index) => { const s=window.api.scene; return {time:window.api.state.time, frame:s.articulation.frames[index], target:s.articulation.target}; }""", frame_index)
                    path = out_prefix.with_name(out_prefix.name + f"-pose-{index:02d}.png")
                    page.locator("#root").screenshot(path=str(path))
                    pose_files.append(path)
                    poses.append({"index": index, "time": time, "screenshot": path.name, "state": state})
                page.evaluate("window.api.setTime(0)")
                before = page.evaluate("({time:window.api.state.time,yaw:window.api.scene.camera.yaw,zoom:window.api.scene.camera.zoom})")
                page.evaluate("window.api.play()")
                page.wait_for_timeout(450)
                page.evaluate("window.api.pause()")
                after = page.evaluate("({time:window.api.state.time})")
                page.evaluate("window.api.setTime(window.api.scene.time.duration*0.95)")
                page.wait_for_timeout(120)
                seek_time = page.evaluate("window.api.state.time")
                box = page.locator("canvas.mt-gpu" if first["mode"] == "webgpu" else "canvas.mt-gl").bounding_box()
                page.mouse.move(box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.5)
                page.mouse.down(); page.mouse.move(box["x"] + box["width"] * 0.70, box["y"] + box["height"] * 0.56, steps=8); page.mouse.up()
                page.mouse.wheel(0, -260); page.wait_for_timeout(150)
                final = page.evaluate("window.api.evidence()")
                page.locator("#root").screenshot(path=str(out_prefix.with_suffix(".png")))
                if errors:
                    raise SystemExit(f"browser page errors: {errors}")
                evidence = {
                    "schema": "journals.robotics.provider.browser-evidence.v1",
                    "scope": "standalone browser test; not the deployed notebook and not the Loam IPC call",
                    "mode": first["mode"],
                    "adapter": first.get("adapter"),
                    "initial": first,
                    "poses": poses,
                    "play": {"before": before, "after": after},
                    "seek": {"time": seek_time, "duration": first["scene"]["duration_s"]},
                    "orbit": {"before_yaw": before["yaw"], "after_yaw": page.evaluate("window.api.scene.camera.yaw")},
                    "zoom": {"before": before["zoom"], "after": page.evaluate("window.api.scene.camera.zoom")},
                    "final": final,
                    "page_errors": errors,
                    "url": url,
                }
                out_prefix.with_suffix(".json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
            finally:
                browser.close()
    finally:
        server.shutdown()

    pattern = str(out_prefix.with_name(out_prefix.name + "-pose-%02d.png"))
    gif = out_prefix.with_suffix(".gif")
    mp4 = out_prefix.with_suffix(".mp4")
    webm = out_prefix.with_suffix(".webm")
    media = {
        "gif": ffmpeg(["-framerate", "4", "-i", pattern,
                       "-vf", "scale=560:560:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse",
                       "-loop", "0", str(gif)]),
        "mp4": ffmpeg(["-framerate", "4", "-i", pattern, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                       "-movflags", "+faststart", str(mp4)]),
        "webm": ffmpeg(["-framerate", "4", "-i", pattern, "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "35", str(webm)]),
    }
    evidence = json.loads(out_prefix.with_suffix(".json").read_text(encoding="utf-8"))
    evidence["media"] = {
        "poses": [p.name for p in pose_files],
        "gif": {"path": gif.name, "bytes": gif.stat().st_size if gif.exists() else 0, **media["gif"]},
        "mp4": {"path": mp4.name, "bytes": mp4.stat().st_size if mp4.exists() else 0, **media["mp4"]},
        "webm": {"path": webm.name, "bytes": webm.stat().st_size if webm.exists() else 0, **media["webm"]},
    }
    out_prefix.with_suffix(".json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "mode": evidence["mode"], "articulation": evidence["initial"]["scene"]["articulation"],
                      "poses": len(pose_files), "media": {k: v["ok"] for k, v in media.items()}}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
