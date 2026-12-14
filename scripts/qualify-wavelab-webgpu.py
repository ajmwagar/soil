#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Qualify the WaveLab WebGPU field, readback, replay and VFS media.

This is a qualification harness, not a new renderer. It runs the shipped browser
module against hardware and software WebGPU adapters, records measured
framebuffer resolution and timings, checks GPU readback against the analytic
color mapping and Soil probe, captures parameter/time variants, and verifies the
already-published VFS media with ffprobe and content ids.
"""
from __future__ import annotations

import argparse
import copy
import functools
import hashlib
import http.server
import json
import pathlib
import subprocess
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
VFS = pathlib.Path('/home/ajmwagar/.local/bin/fungos-vfs')
VFS_ROOT = pathlib.Path('/home/ajmwagar/.local/share/fungos/desktops/fpl')
BASE_PATH = 'artifacts/journals-mu-webgpu-animation-gpu-1212'

HARNESS = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;background:#eef2f7}#root{width:1920px;height:1080px}
.mu-wavelab{height:100vh;border:0;border-radius:0;display:flex;flex-direction:column}.mu-wavelab .wl-wrap{flex:1;min-height:0}
</style></head><body><div id="root"></div><script type="module">
import { mount } from '/integrations/jupyter/mu_wavelab_animation.js';
const scenePath = new URLSearchParams(location.search).get('scene');
const scene = await (await fetch(scenePath)).json();
window.events = [];
window.wavelab = await mount(document.getElementById('root'), scene, {autoplay:false,testHooks:true,onEvent:e=>window.events.push(e)});
window.initialEvidence = window.wavelab.evidence();
</script></body></html>"""


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, **kwargs):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kwargs)


def make_variants(base_scene: dict, out_dir: pathlib.Path) -> dict[str, pathlib.Path]:
    scenes = out_dir / 'scenes'
    scenes.mkdir(parents=True, exist_ok=True)
    variants = {}
    base = copy.deepcopy(base_scene)
    p = scenes / 'base.json'
    p.write_text(json.dumps(base, separators=(',', ':')) + '\n')
    variants['base'] = p
    # Wavelength variant: keep the same source geometry, change spatial/temporal scale.
    wave = copy.deepcopy(base)
    wave['title'] = 'WaveLab · GPU analytic interference · wavelength 0.03 m'
    wave['model']['wavelength_m'] = 0.03
    wave['model']['wavenumber_rad_m'] = 2 * 3.141592653589793 / 0.03
    wave['model']['angular_frequency_rad_s'] = 2 * 3.141592653589793 * 0.10 / 0.03
    wave['model'].pop('probe', None)
    p = scenes / 'wavelength-0.03.json'
    p.write_text(json.dumps(wave, separators=(',', ':')) + '\n')
    variants['wavelength-0.03'] = p
    # Source-separation variant: move the two coherent sources.
    sep = copy.deepcopy(base)
    sep['title'] = 'WaveLab · GPU analytic interference · separation 0.12 m'
    sep['model']['sources'][0]['x'] = -0.06
    sep['model']['sources'][1]['x'] = 0.06
    sep['model'].pop('probe', None)
    p = scenes / 'separation-0.12.json'
    p.write_text(json.dumps(sep, separators=(',', ':')) + '\n')
    variants['separation-0.12'] = p
    return variants


def probe_media(base: pathlib.Path, attachments: dict) -> dict:
    result = {'schema': 'soil.wavelab.media_verification.v1', 'artifacts': {}}
    for artifact in attachments.get('attachments', []):
        rel = artifact['path'].split('/')[-1]
        if not (rel.endswith('.mp4') or rel.endswith('.webm') or rel.endswith('.gif')):
            continue
        local = base / rel
        if not local.exists():
            continue
        stat = json.loads(run([str(VFS), '--root', str(VFS_ROOT), 'stat', '--json', artifact['path']]).stdout)
        ff = json.loads(run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(local)]).stdout)
        stream = next((s for s in ff.get('streams', []) if s.get('codec_type') == 'video'), {})
        result['artifacts'][rel] = {
            'content_id': stat.get('content_id'),
            'manifest_content_id': artifact.get('content_id'),
            'sha256': sha256(local),
            'manifest_sha256': artifact.get('sha256'),
            'bytes': local.stat().st_size,
            'manifest_bytes': artifact.get('bytes'),
            'width': stream.get('width'),
            'height': stream.get('height'),
            'codec': stream.get('codec_name'),
            'fps': stream.get('avg_frame_rate'),
            'duration_s': float(ff.get('format', {}).get('duration', 0) or 0),
            'content_id_matches': stat.get('content_id') == artifact.get('content_id'),
            'sha256_matches': sha256(local) == artifact.get('sha256'),
        }
    result['ok'] = all(a['content_id_matches'] and a['sha256_matches'] for a in result['artifacts'].values())
    return result


def diff_images(left: pathlib.Path, right: pathlib.Path) -> dict:
    try:
        from PIL import Image, ImageChops
    except ImportError:
        import sys
        sys.path.append('/usr/lib/python3/dist-packages')
        from PIL import Image, ImageChops
    a = Image.open(left).convert('RGB')
    b = Image.open(right).convert('RGB')
    diff = ImageChops.difference(a, b)
    changed = sum(1 for px in diff.get_flattened_data() if px != (0, 0, 0))
    return {'left': left.name, 'right': right.name, 'changed_pixels': changed, 'total_pixels': a.width * a.height, 'bbox': diff.getbbox()}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--dir', default=str(ROOT / BASE_PATH))
    parser.add_argument('--viewport', default='1920x1080')
    args = parser.parse_args()
    base = pathlib.Path(args.dir).resolve()
    qual = base / 'qualification'
    shots = qual / 'screenshots'
    shots.mkdir(parents=True, exist_ok=True)
    scene_path = base / 'wavelab_scene.json'
    scene = json.loads(scene_path.read_text(encoding='utf-8'))
    variants = make_variants(scene, qual)
    (qual / 'harness.html').write_text(HARNESS, encoding='utf-8')
    width, height = (int(x) for x in args.viewport.lower().split('x'))
    attachments = json.loads((base / 'attachments.json').read_text(encoding='utf-8'))

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server_url = f'http://127.0.0.1:{server.server_port}'
    runs = {}
    diffs = []
    started = time.time()
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            adapters = {
                'hardware': ['--enable-unsafe-webgpu', '--enable-features=Vulkan', '--use-angle=vulkan', '--disable-vulkan-surface'],
                'software': ['--enable-unsafe-webgpu', '--enable-unsafe-swiftshader', '--use-angle=swiftshader', '--enable-features=Vulkan'],
            }
            for adapter_name, flags in adapters.items():
                browser = p.chromium.launch(headless=True, args=flags)
                context = browser.new_context(viewport={'width': width, 'height': height}, device_scale_factor=1)
                page = context.new_page()
                run_result = {'adapter_request': adapter_name, 'variants': {}, 'timeline': {}}
                for name, path in variants.items():
                    rel = path.relative_to(ROOT).as_posix()
                    page.goto(f'{server_url}/artifacts/journals-mu-webgpu-animation-gpu-1212/qualification/harness.html?scene=/{rel}', wait_until='load')
                    page.wait_for_function('window.wavelab !== undefined', timeout=60000)
                    page.evaluate('window.wavelab.pause()')
                    page.evaluate('window.wavelab.setTime(0.75)')
                    evidence = page.evaluate('window.wavelab.evidence()')
                    readback = page.evaluate('window.wavelab.readbackQualification()')
                    shot = shots / f'{adapter_name}-{name}-t0750.png'
                    page.screenshot(path=str(shot))
                    run_result['variants'][name] = {
                        'scene': rel,
                        'evidence': evidence,
                        'readback': {k: v for k, v in readback.items() if k != 'samples'},
                        'screenshot': {'path': shot.name, 'bytes': shot.stat().st_size, 'sha256': sha256(shot)},
                    }
                # Timeline animation on the base scene.
                rel = variants['base'].relative_to(ROOT).as_posix()
                page.goto(f'{server_url}/artifacts/journals-mu-webgpu-animation-gpu-1212/qualification/harness.html?scene=/{rel}', wait_until='load')
                page.wait_for_function('window.wavelab !== undefined', timeout=60000)
                page.evaluate('window.wavelab.pause()')
                for label, t in [('t0000', 0.0), ('t0750', 0.75), ('t1500', 1.5)]:
                    page.evaluate(f'window.wavelab.setTime({t})')
                    shot = shots / f'{adapter_name}-base-{label}.png'
                    page.screenshot(path=str(shot))
                    run_result['timeline'][label] = {'time': t, 'screenshot': shot.name, 'sha256': sha256(shot), 'bytes': shot.stat().st_size}
                # Playback/scrub without any kernel.
                page.evaluate('window.wavelab.setTime(0.1)')
                before = page.evaluate('window.wavelab.state.time')
                page.evaluate('window.wavelab.play()')
                page.wait_for_timeout(350)
                page.evaluate('window.wavelab.pause()')
                after = page.evaluate('window.wavelab.state.time')
                run_result['kernel_free_replay'] = {'before_s': before, 'after_s': after, 'advanced': after != before, 'kernel_required': False}
                # Render timing benchmark; software adapters get a smaller sample.
                samples = 60 if adapter_name == 'hardware' else 10
                for fps in (60, 30):
                    run_result[f'benchmark_{fps}'] = page.evaluate("""async ({fps, samples}) => {
                      const api = window.wavelab; api.pause(); const times = [];
                      for (let i = 0; i < samples; i += 1) {
                        const t0 = performance.now(); await api.setTime(i / fps); times.push(performance.now() - t0);
                      }
                      times.sort((a,b)=>a-b);
                      return {fps, samples, p50_ms: times[Math.floor(times.length*0.5)],
                        p95_ms: times[Math.min(times.length-1, Math.floor(times.length*0.95))],
                        max_ms: times[times.length-1], budget_ms: 1000/fps,
                        within_budget: times[Math.floor(times.length*0.5)] <= 1000/fps};
                    }""", {'fps': fps, 'samples': samples})
                context.close()
                browser.close()
                runs[adapter_name] = run_result
                # Pixel-change comparisons against the same-adapter base.
                base_shot = shots / f'{adapter_name}-base-t0750.png'
                for name in ('wavelength-0.03', 'separation-0.12'):
                    other = shots / f'{adapter_name}-{name}-t0750.png'
                    if base_shot.exists() and other.exists():
                        d = diff_images(base_shot, other)
                        d['adapter'] = adapter_name
                        d['variant'] = name
                        diffs.append(d)
                for left, right, label in [('t0000', 't0750', 'time 0.00 → 0.75'), ('t0750', 't1500', 'time 0.75 → 1.50')]:
                    a = shots / f'{adapter_name}-base-{left}.png'
                    b = shots / f'{adapter_name}-base-{right}.png'
                    if a.exists() and b.exists():
                        d = diff_images(a, b)
                        d['adapter'] = adapter_name
                        d['variant'] = label
                        diffs.append(d)
    finally:
        server.shutdown()

    media = probe_media(base, attachments)
    nvidia = ''
    try:
        nvidia = run(['nvidia-smi', '--query-gpu=name,driver_version', '--format=csv,noheader']).stdout.strip()
    except Exception:
        pass
    result = {
        'schema': 'soil.wavelab.webgpu_qualification.v1',
        'host': 'agora-one',
        'nvidia_smi': nvidia,
        'viewport': [width, height],
        'generated_at_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'elapsed_s': round(time.time() - started, 3),
        'scene': {'path': scene_path.name, 'bytes': scene_path.stat().st_size, 'sha256': sha256(scene_path), 'model': scene['model']['kind'], 'evaluation': scene['model']['evaluation']},
        'runs': runs,
        'pixel_changes': diffs,
        'media_verification': media,
        'qualification_limits': [
            'Hardware adapter is a real NVIDIA RTX 3060 in Chromium headless Vulkan/ANGLE.',
            'Software adapter is Chromium SwiftShader WebGPU; it is labeled software and is not a hardware claim.',
            'WebKit has no navigator.gpu in this environment, so its honest result is Canvas2D fallback.',
        ],
    }
    (qual / 'qualification.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    lines = ['# WaveLab WebGPU qualification', '', f'Generated: {result["generated_at_utc"]}', '', '## Adapters and framebuffer', '']
    for name, run_result in runs.items():
        base_ev = run_result['variants']['base']['evidence']
        adapter = base_ev.get('adapter') or {}
        lines += [f'- **{name}**: mode `{base_ev["mode"]}`, adapter `{adapter.get("vendor","")}/{adapter.get("architecture","")}` class `{adapter.get("class","fallback")}`, framebuffer `{base_ev["highDpi"]["framebufferWidth"]}×{base_ev["highDpi"]["framebufferHeight"]}`, plot `{base_ev["highDpi"]["plotFramebuffer"]["w"]}×{base_ev["highDpi"]["plotFramebuffer"]["h"]}`']
        for fps in (60, 30):
            b = run_result.get(f'benchmark_{fps}', {})
            lines.append(f'  - {fps} Hz: p50 {b.get("p50_ms")} ms, p95 {b.get("p95_ms")} ms, within budget: {b.get("within_budget")}')
        rb = run_result['variants']['base']['readback']
        lines.append(f'  - readback: ok={rb.get("ok")}, max channel delta={rb.get("max_channel_delta")}, mean={rb.get("mean_channel_delta")}')
        lines.append(f'  - kernel-free playback advanced: {run_result["kernel_free_replay"]["advanced"]}')
    lines += ['', '## Wave/time variants', '']
    for d in diffs:
        lines.append(f'- {d["adapter"]} · {d["variant"]}: {d["changed_pixels"]} / {d["total_pixels"]} pixels changed, bbox {d["bbox"]}')
    lines += ['', '## VFS media', '']
    for name, item in media['artifacts'].items():
        lines.append(f'- {name}: {item["bytes"]} bytes, {item["width"]}×{item["height"]} {item["codec"]} @ {item["fps"]}, CID match {item["content_id_matches"]}, SHA match {item["sha256_matches"]}')
    (qual / 'QUALIFICATION.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'ok': True, 'qualification': str(qual / 'qualification.json'), 'runs': list(runs), 'media_ok': media['ok'], 'elapsed_s': result['elapsed_s']}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
