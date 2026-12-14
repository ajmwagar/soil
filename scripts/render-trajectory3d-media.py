#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Pre-render poster/video from the same typed 3D scene used by the notebook.

Pixels come from a real Chromium page running the shipped module (WebGPU where
available, otherwise the labeled fallback). Encoding uses the host's existing
ffmpeg. Frames are intermediate files, not notebook content.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import pathlib
import subprocess
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]


def run(command, **kwargs):
    return subprocess.run(command, check=True, capture_output=True, text=True, **kwargs)


def probe(path):
    data = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]).stdout)
    stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return {"bytes": path.stat().st_size, "format": data.get("format", {}).get("format_name"),
            "duration_s": float(data.get("format", {}).get("duration", 0) or 0),
            "width": stream.get("width"), "height": stream.get("height"), "codec": stream.get("codec_name"),
            "avg_frame_rate": stream.get("avg_frame_rate"), "nb_frames": stream.get("nb_frames")}


def launch_chromium(playwright):
    return playwright.chromium.launch(headless=True, args=[
        "--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan", "--disable-vulkan-surface",
    ])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", default=str(ROOT / "artifacts/journals-chaoslab-3d-webgpu-1212/lorenz_trajectory_scene.json"))
    parser.add_argument("--scene-rho35", default=str(ROOT / "integrations/jupyter/fixtures/lorenz_trajectory_scene_rho35.json"))
    parser.add_argument("--replay", default=str(ROOT / "artifacts/journals-chaoslab-3d-webgpu-1212/lorenz_trajectory_replay.html"))
    parser.add_argument("--output", default=str(ROOT / "artifacts/journals-chaoslab-3d-webgpu-1212"))
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--fps", type=int, default=30)
    args = parser.parse_args()
    from playwright.sync_api import sync_playwright

    output = pathlib.Path(args.output); frames_dir = output / "frames"; frames_dir.mkdir(parents=True, exist_ok=True)
    scene = json.loads(pathlib.Path(args.scene).read_text(encoding="utf-8"))
    duration = float(scene["time"]["duration"])
    capture_seconds = min(args.seconds, duration)
    frame_times = [i / args.fps for i in range(round(capture_seconds * args.fps) + 1)]

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    replay = pathlib.Path(args.replay).resolve()
    url = f"http://127.0.0.1:{server.server_port}/{replay.relative_to(ROOT.resolve())}"
    started = time.time(); webkit_evidence = None; webkit_png = None
    try:
        with sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            context = browser.new_context(viewport={"width": args.width, "height": args.height}, device_scale_factor=1)
            page = context.new_page(); page.goto(url, wait_until="load")
            page.wait_for_function("window.trajectory3d !== undefined", timeout=30000)
            page.add_style_tag(content="html,body{background:#fff} main{max-width:none;margin:0;padding:0}.mu-traj3d{height:100vh;border:0;border-radius:0}.mu-traj3d .mt-wrap{min-height:0}")
            page.evaluate("window.trajectory3d.pause()")
            page.evaluate("window.trajectory3d.setTime(0)"); page.evaluate("window.trajectory3d.renderFrame()")
            initial = page.evaluate("window.trajectory3d.evidence()")
            benchmarks = {}
            for fps in (60, 30):
                benchmarks[str(fps)] = page.evaluate("""async ({fps,samples}) => {
                  const api=window.trajectory3d; api.pause(); const times=[];
                  for(let i=0;i<samples;i++){ const t=performance.now(); await api.setTime(i/fps); times.push(performance.now()-t); }
                  times.sort((a,b)=>a-b);
                  return {fps,samples,p50_ms:times[Math.floor(times.length*.5)],p95_ms:times[Math.min(times.length-1,Math.floor(times.length*.95))],max_ms:times[times.length-1],budget_ms:1000/fps,within_budget:times[Math.floor(times.length*.5)]<=1000/fps};
                }""", {"fps": fps, "samples": 60})
                page.evaluate("window.trajectory3d.setTime(0)")
            interaction = page.evaluate("""async () => {
              const api=window.trajectory3d; const box=api.canvas.getBoundingClientRect(); const times=[];
              for(let i=0;i<30;i++){ const t=performance.now(); api.pickAt(box.left+box.width*.5,box.top+box.height*.5); times.push(performance.now()-t); }
              times.sort((a,b)=>a-b); return {samples:times.length,p50_ms:times[Math.floor(times.length*.5)],p95_ms:times[Math.min(times.length-1,Math.floor(times.length*.95))]};
            }""")
            samples = []
            for index, t in enumerate(frame_times):
                page.evaluate(f"window.trajectory3d.setTime({t!r})")
                page.wait_for_timeout(8)
                path = frames_dir / f"frame-{index:04d}.png"
                page.screenshot(path=str(path))
                samples.append({"index": index, "t": t, "render_ms": page.evaluate("window.trajectory3d.state.lastRenderMs"),
                                "png": path.name, "png_bytes": path.stat().st_size})
            # Keep the poster inside the timebase: an exact end value can wrap
            # to the start for looping scenes and produce a nearly empty view.
            poster_t = min(20.0, max(0.0, duration * 0.85))
            page.evaluate(f"window.trajectory3d.setTime({poster_t!r})"); page.wait_for_timeout(30)
            page.screenshot(path=str(output / "trajectory3d-poster.png"))
            canvas_box = page.locator("canvas.mt-gpu").bounding_box()
            if canvas_box:
                cx, cy = canvas_box["x"] + canvas_box["width"] * .55, canvas_box["y"] + canvas_box["height"] * .5
                page.mouse.move(cx, cy); page.mouse.down(); page.mouse.move(cx + 120, cy + 45, steps=12); page.mouse.up(); page.wait_for_timeout(50)
                page.screenshot(path=str(output / "trajectory3d-orbit.png"))
            readback = page.evaluate("window.trajectory3d.readPixelsBase64()")
            evidence = page.evaluate("window.trajectory3d.evidence()")
            context.close(); browser.close()
            # WebKit is the actual Safari engine available here; it must report WebGL2/Canvas2D honestly.
            try:
                wk = playwright.webkit.launch(headless=True)
                wk_context = wk.new_context(viewport={"width": 1280, "height": 800})
                wk_page = wk_context.new_page(); wk_page.goto(url, wait_until="load")
                wk_page.wait_for_function("window.trajectory3d !== undefined", timeout=30000)
                wk_page.evaluate("window.trajectory3d.setTime(20)"); wk_page.wait_for_timeout(120)
                webkit_evidence = wk_page.evaluate("window.trajectory3d.evidence()")
                webkit_png = output / "trajectory3d-webkit-fallback.png"; wk_page.screenshot(path=str(webkit_png))
                wk.close()
            except Exception as error:  # pragma: no cover - WebKit may be absent
                webkit_evidence = {"error": str(error)}
            # The rho=35 scene is the same renderer/contract with a different Soil result.
            rho35_page = None
            if pathlib.Path(args.scene_rho35).is_file():
                rho35 = json.loads(pathlib.Path(args.scene_rho35).read_text(encoding="utf-8"))
                rho35_path = output / "rho35_replay.html"
                subprocess.run([sys.executable, str(ROOT / "scripts/build-trajectory3d-replay.py"), "--scene", args.scene_rho35, "--output", str(rho35_path)], check=True, capture_output=True, text=True)
                browser = launch_chromium(playwright)
                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                rho35_page = ctx.new_page(); rho35_page.goto(f"http://127.0.0.1:{server.server_port}/{rho35_path.relative_to(ROOT)}", wait_until="load")
                rho35_page.wait_for_function("window.trajectory3d !== undefined", timeout=30000)
                rho35_page.evaluate("window.trajectory3d.pause(); window.trajectory3d.setTime(20);")
                rho35_page.wait_for_timeout(100); rho35_page.screenshot(path=str(output / "trajectory3d-rho35.png"))
                rho35_evidence = rho35_page.evaluate("window.trajectory3d.evidence()")
                ctx.close(); browser.close()
            else:
                rho35_evidence = None
    finally:
        server.shutdown()

    media = {}
    mp4 = output / "lorenz-trajectory-10s.mp4"
    run(["ffmpeg", "-y", "-framerate", str(args.fps), "-i", str(frames_dir / "frame-%04d.png"), "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4)])
    media["mp4"] = probe(mp4)
    webm = output / "lorenz-trajectory-10s.webm"
    run(["ffmpeg", "-y", "-framerate", str(args.fps), "-i", str(frames_dir / "frame-%04d.png"), "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "34", "-pix_fmt", "yuv420p", str(webm)])
    media["webm"] = probe(webm)
    gif = output / "lorenz-trajectory-preview.gif"
    run(["ffmpeg", "-y", "-framerate", str(args.fps), "-i", str(frames_dir / "frame-%04d.png"), "-vf", "fps=10,scale=640:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer", "-loop", "0", str(gif)])
    media["gif"] = probe(gif)
    receipt = {
        "schema": "soil.trajectory3d.media_receipt.v1",
        "scene": str(pathlib.Path(args.scene)), "scene_schema": scene["schema"],
        "scene_bytes": pathlib.Path(args.scene).stat().st_size,
        "renderer_evidence": initial, "final_evidence": evidence, "webkit_evidence": webkit_evidence,
        "rho35_evidence": rho35_evidence, "benchmarks": benchmarks, "interaction": interaction,
        "poster": {"path": "trajectory3d-poster.png", "bytes": (output / "trajectory3d-poster.png").stat().st_size, "time_s": poster_t},
        "orbit": {"path": "trajectory3d-orbit.png", "bytes": (output / "trajectory3d-orbit.png").stat().st_size},
        "webkit_png": {"path": str(webkit_png.name), "bytes": webkit_png.stat().st_size} if webkit_png and webkit_png.exists() else None,
        "frames": samples, "gpu_readback_base64_bytes": len(readback or ""), "media": media,
        "ffmpeg": run(["ffmpeg", "-version"]).stdout.splitlines()[0], "viewport": [args.width, args.height],
        "capture_seconds": capture_seconds, "elapsed_s": round(time.time() - started, 3),
        "limitations": ["Pixels are real Chromium screenshots of the shipped scene; GPU readback is recorded separately.",
                        "The video is a bounded short replay from the same scene, not a per-frame notebook array.",
                        "WebKit reports its actual WebGL2/Canvas2D fallback; no Safari WebGPU claim is made."],
    }
    (output / "media-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "mode": evidence["mode"], "adapter": evidence["adapter"], "frames": len(samples),
                      "poster_bytes": receipt["poster"]["bytes"], "media": media, "elapsed_s": receipt["elapsed_s"]}, indent=2))
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main())
