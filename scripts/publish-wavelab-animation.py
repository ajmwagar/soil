#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Publish the bounded WaveLab animation artifacts to the authorized FPL VFS.

Only the existing content-addressed VFS CLI is used. Frame directories and the
local workbench staging copy are intentionally excluded; the persisted set is
the typed scene, fixed replay, posters, media, receipts/logs and source.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

VFS = Path('/home/ajmwagar/.local/bin/fungos-vfs')
ROOT = Path('/home/ajmwagar/.local/share/fungos/desktops/fpl')
DEFAULT_BASE = 'artifacts/journals-mu-webgpu-animation-1212'

ROLES = {
    'wavelab_scene.json': 'typed-scene-and-scientific-arrays',
    'wavelab_replay.html': 'standalone-no-kernel-replay',
    'poster.png': 'poster',
    'poster-hover.png': 'hover-screenshot',
    'wavelab-animation-1080p.mp4': 'media-1080p-h264',
    'wavelab-animation-1080p.webm': 'media-1080p-vp9',
    'wavelab-animation-640.gif': 'media-compact-gif',
    'media-receipt.json': 'browser-gpu-and-media-receipt',
    'executed/WaveLabAnimation.ipynb': 'executed-notebook-poster',
    'source/WaveLabAnimation.ipynb': 'source-notebook',
}


def run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


def sha256(path: Path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def put(path: Path, target: str, media_type='application/octet-stream'):
    run([str(VFS), '--root', str(ROOT), '--actor', 'avery@fpl.dev', 'put',
         '--media-type', media_type, str(path), target])
    stat = json.loads(run([str(VFS), '--root', str(ROOT), 'stat', '--json', target]).stdout)
    return stat


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--dir', default='artifacts/wavelab-animation-1212')
    parser.add_argument('--base', default=DEFAULT_BASE)
    args = parser.parse_args()
    base = Path(args.dir).resolve()
    BASE = args.base
    artifacts = []
    for path in sorted(base.rglob('*')):
        if not path.is_file():
            continue
        rel = path.relative_to(base).as_posix()
        if rel.startswith('frames/') or rel.startswith('workbench/') or rel in ('VFS-MANIFEST.json', 'attachments.json'):
            continue
        target = f'{BASE}/{rel}'
        mime = 'application/json' if rel.endswith('.json') else (
            'text/html' if rel.endswith('.html') else (
                'image/png' if rel.endswith('.png') else (
                    'video/mp4' if rel.endswith('.mp4') else (
                        'video/webm' if rel.endswith('.webm') else (
                            'image/gif' if rel.endswith('.gif') else (
                                'application/x-ipynb+json' if rel.endswith('.ipynb') else (
                                    'text/plain' if rel.endswith(('.py', '.js', '.log', '.md')) else 'application/octet-stream')))))))
        stat = put(path, target, mime)
        artifacts.append({
            'path': target, 'role': ROLES.get(rel, 'evidence'),
            'sha256': sha256(path), 'content_id': stat.get('content_id'),
            'bytes': path.stat().st_size, 'media_type': mime,
        })
        print(rel, stat.get('content_id'))
    manifest = {
        'schema': 'soil.journals.files.v1',
        'journal': 'WaveLabAnimation',
        'principal': 'avery@fpl.dev',
        'desktop': 'fpl',
        'contract': 'soil.field.scalar.animation.v1',
        'source_revision': 'feat/journals-mu-webgpu-animation-1212',
        'artifact_root': f'vfs://fpl/{BASE}/',
        'scopes': ['journal:WaveLabAnimation', 'artifacts:read'],
        'artifacts': artifacts,
        'notes': [
            'Frame sequences are not persisted; only the typed scene, poster, replay and encoded media.',
            'No secrets, Personal data or cross-principal artifacts are included.',
            'Replay is self-contained and does not require a running kernel.',
        ],
    }
    manifest_path = base / 'VFS-MANIFEST.json'
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    manifest_stat = put(manifest_path, f'{BASE}/VFS-MANIFEST.json', 'application/json')
    attachments = {
        'schema': 'soil.journals.attachments.v1',
        'principal': 'avery@fpl.dev',
        'desktop': 'fpl',
        'journal': 'WaveLabAnimation',
        'manifest': {'path': f'vfs://fpl/{BASE}/VFS-MANIFEST.json', 'content_id': manifest_stat.get('content_id')},
        'attachments': artifacts,
        'replay': next((a for a in artifacts if a['role'] == 'standalone-no-kernel-replay'), None),
        'scene': next((a for a in artifacts if a['role'] == 'typed-scene-and-scientific-arrays'), None),
        'poster': next((a for a in artifacts if a['role'] == 'poster'), None),
        'media': [a for a in artifacts if a['role'].startswith('media-')],
    }
    attachments_path = base / 'attachments.json'
    attachments_path.write_text(json.dumps(attachments, indent=2) + '\n', encoding='utf-8')
    attachments_stat = put(attachments_path, f'{BASE}/attachments.json', 'application/json')
    print(json.dumps({
        'ok': True,
        'manifest': {'path': f'vfs://fpl/{BASE}/VFS-MANIFEST.json', 'content_id': manifest_stat.get('content_id')},
        'attachments': {'path': f'vfs://fpl/{BASE}/attachments.json', 'content_id': attachments_stat.get('content_id')},
        'artifacts': len(artifacts),
    }, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
