#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Render the actual browser scene to a poster and 1080p MP4/WebM/GIF.

The pixels come from a real Chromium page running the shipped WebGPU module;
the script records the reported adapter/mode and GPU readback evidence. Encoding
uses the host's existing ffmpeg binary, not a second media stack. Frames are
intermediate files only and are not written into the notebook.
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

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_SCENE = ROOT / "artifacts" / "journals-mu-webgpu-animation-gpu-1212" / "wavelab_scene.json"
DEFAULT_REPLAY = ROOT / "artifacts" / "journals-mu-webgpu-animation-gpu-1212" / "wavelab_replay.html"


def run(cmd, **kwargs):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kwargs)


def probe(path):
    result = run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)])
    data = json.loads(result.stdout)
    stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return {
        "bytes": path.stat().st_size,
        "format": data.get("format", {}).get("format_name"),
        "duration_s": float(data.get("format", {}).get("duration", 0) or 0),
        "width": stream.get("width"),
        "height": stream.get("height"),
        "codec": stream.get("codec_name"),
        "avg_frame_rate": stream.get("avg_frame_rate"),
        "nb_frames": stream.get("nb_frames"),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", default=str(DEFAULT_SCENE))
    parser.add_argument("--replay", default=str(DEFAULT_REPLAY))
    parser.add_argument("--output", default=str(ROOT / "artifacts" / "journals-mu-webgpu-animation-gpu-1212"))
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    args = parser.parse_args()

    from playwright.sync_api import sync_playwright

    output = pathlib.Path(args.output)
    frames_dir = output / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    scene = json.loads(pathlib.Path(args.scene).read_text(encoding="utf-8"))
    if scene.get("model"):
        fps = int(scene["playback"]["fps"])
        duration = float(scene["model"]["time"]["duration_s"])
        frame_times = [i / fps for i in range(round(duration * fps) + 1)]
    else:
        frame_times = [float(f["t"]) for f in scene["frames"]]

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT)),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    replay = pathlib.Path(args.replay).resolve()
    url = f"http://127.0.0.1:{server.server_port}/{replay.relative_to(ROOT.resolve())}"
    started = time.time()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=[
                "--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan",
                "--disable-vulkan-surface",
            ])
            context = browser.new_context(viewport={"width": args.width, "height": args.height}, device_scale_factor=1)
            page = context.new_page()
            page.goto(url, wait_until="load")
            page.wait_for_function("window.wavelab !== undefined", timeout=30000)
            page.add_style_tag(content="""
              html,body{background:#fff} main{max-width:none;margin:0;padding:0}
              .mu-wavelab{height:100vh;border:0;border-radius:0}.mu-wavelab .wl-wrap{min-height:0}
            """)
            page.evaluate("window.wavelab.pause()")
            # Warm up shader/pipeline and readback before timing and capture.
            page.evaluate(f"window.wavelab.setTime({frame_times[0]})")
            page.evaluate("window.wavelab.renderFrame()")
            initial = page.evaluate("window.wavelab.evidence()")
            probe_validation = page.evaluate("window.wavelab.validateProbe()")
            benchmarks = {}
            for benchmark_fps in (60, 30):
                benchmarks[str(benchmark_fps)] = page.evaluate("""async ({fps, samples}) => {
                  const api = window.wavelab;
                  api.pause();
                  const times = [];
                  for (let i = 0; i < samples; i += 1) {
                    const start = performance.now();
                    await api.setTime(i / fps);
                    times.push(performance.now() - start);
                  }
                  times.sort((a, b) => a - b);
                  return {
                    fps, samples,
                    p50_ms: times[Math.floor(times.length * 0.5)],
                    p95_ms: times[Math.min(times.length - 1, Math.floor(times.length * 0.95))],
                    max_ms: times[times.length - 1],
                    budget_ms: 1000 / fps,
                    within_budget: times[Math.floor(times.length * 0.5)] <= 1000 / fps,
                  };
                }""", {"fps": benchmark_fps, "samples": 60})
                page.evaluate(f"window.wavelab.setTime({frame_times[0]})")
            samples = []
            for index, t in enumerate(frame_times):
                page.evaluate(f"window.wavelab.setTime({t!r})")
                page.wait_for_timeout(12)
                path = frames_dir / f"frame-{index:04d}.png"
                page.screenshot(path=str(path))
                samples.append({
                    "index": index,
                    "t": t,
                    "render_ms": page.evaluate("window.wavelab.state.lastRenderMs"),
                    "frame": page.evaluate("window.wavelab.state.frameIndex"),
                    "png": path.name,
                    "png_bytes": path.stat().st_size,
                })
            poster_t = 0.75 if any(abs(t - 0.75) < 0.5 for t in frame_times) else frame_times[len(frame_times) // 2]
            page.evaluate(f"window.wavelab.setTime({poster_t!r})")
            page.wait_for_timeout(30)
            page.screenshot(path=str(output / "poster.png"))
            canvas_box = page.locator("canvas.wl-gpu").bounding_box()
            if canvas_box:
                page.mouse.move(canvas_box["x"] + canvas_box["width"] * 0.5, canvas_box["y"] + canvas_box["height"] * 0.5)
                page.wait_for_timeout(80)
                page.screenshot(path=str(output / "poster-hover.png"))
            readback = page.evaluate("window.wavelab.readPixelsBase64()")
            evidence = page.evaluate("window.wavelab.evidence()")
            events = page.evaluate("window.events || []")
            context.close()
            browser.close()
    finally:
        server.shutdown()

    media = {}
    mp4 = output / "wavelab-animation-1080p.mp4"
    run(["ffmpeg", "-y", "-framerate", str(scene["playback"]["fps"]), "-i", str(frames_dir / "frame-%04d.png"),
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
         "-movflags", "+faststart", str(mp4)])
    media["mp4"] = probe(mp4)
    webm = output / "wavelab-animation-1080p.webm"
    run(["ffmpeg", "-y", "-framerate", str(scene["playback"]["fps"]), "-i", str(frames_dir / "frame-%04d.png"),
         "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "34", "-pix_fmt", "yuv420p", str(webm)])
    media["webm"] = probe(webm)
    gif = output / "wavelab-animation-640.gif"
    run(["ffmpeg", "-y", "-framerate", str(scene["playback"]["fps"]), "-i", str(frames_dir / "frame-%04d.png"),
         "-vf", "fps=12,scale=640:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer",
         "-loop", "0", str(gif)])
    media["gif"] = probe(gif)

    receipt = {
        "schema": "soil.wavelab.media_receipt.v1",
        "scene": str(pathlib.Path(args.scene)),
        "scene_schema": scene["schema"],
        "scene_bytes": pathlib.Path(args.scene).stat().st_size,
        "renderer_evidence": initial,
        "probe_validation": probe_validation,
        "benchmarks": benchmarks,
        "final_evidence": evidence,
        "events": events,
        "poster": {"path": "poster.png", "bytes": (output / "poster.png").stat().st_size, "time_s": poster_t},
        "poster_hover": {"path": "poster-hover.png", "bytes": (output / "poster-hover.png").stat().st_size if (output / "poster-hover.png").exists() else None},
        "frames": samples,
        "gpu_readback_base64_bytes": len(readback or ""),
        "media": media,
        "ffmpeg": run(["ffmpeg", "-version"]).stdout.splitlines()[0],
        "viewport": [args.width, args.height],
        "elapsed_s": round(time.time() - started, 3),
        "limitations": [
            "Video pixels are real Chromium screenshots of the WebGPU canvas and SVG/Canvas2D overlay; GPU readback is recorded separately.",
            "The GIF is a compact 640px, 12fps preview; MP4/WebM carry the full 1080p sequence.",
            "This is an isolated preview artifact, not a production Journals deployment.",
        ],
    }
    (output / "media-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "mode": evidence["mode"],
        "adapter": evidence["adapter"],
        "frames": len(samples),
        "poster_bytes": receipt["poster"]["bytes"],
        "media": media,
        "elapsed_s": receipt["elapsed_s"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
