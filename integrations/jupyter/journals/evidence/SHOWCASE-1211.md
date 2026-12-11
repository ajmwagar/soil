# Journals Showcase delivery — 2026-12-11

Branch: `feat/journals-first-class-1211`  
Showcase: `workbench/Showcase.ipynb`  
Manifest: `artifacts/transcripts/journals-showcase-1211/attachments.json` (`blake3:8f272ca86ff838027034697746937014312f098e2e0e95d836b96baa9d29e4ec`)

## What was published

Actual evidence images only; no generated mockups. Each image is a declared attachment in a `mycelium.transcript.attachments.v1` manifest, so the existing authenticated `vfs_get` path checks principal, Desktop, content id, media type, size and dimensions before returning an MCP image block.

| Image | VFS path | blake3 content id | PNG size | Dimensions |
|---|---|---|---:|---|
| before-mu-gallery.png | `artifacts/transcripts/journals-showcase-1211/before-mu-gallery.png` | `blake3:d1cbfba3b6a46bcf88a00f7f72f626dac124bf37953be61ff0817ed326a41d71` | 155337 B | 1600×1000 |
| after-mu-gallery-light.png | `artifacts/transcripts/journals-showcase-1211/after-mu-gallery-light.png` | `blake3:d55281705fdbf086b918ccbb2625cda1f14ab6303ed395378bec30148aac76b8` | 164218 B | 1280×1000 |
| after-mu-gallery-dark.png | `artifacts/transcripts/journals-showcase-1211/after-mu-gallery-dark.png` | `blake3:532a04778654af4a54a124853ee48f9cae57e44acd7afcef42b41d568e6c7d46` | 167169 B | 1280×1000 |
| after-mu-gallery-table.png | `artifacts/transcripts/journals-showcase-1211/after-mu-gallery-table.png` | `blake3:e5f9ea0bc26d824015a57c86b39d76be24b8f2df9bf6e5eeff67d56fdf81266e` | 120957 B | 1280×1000 |
| after-mu-gallery-narrow.png | `artifacts/transcripts/journals-showcase-1211/after-mu-gallery-narrow.png` | `blake3:fb2c3b0c94852885b92ed2c858181dfd977f4615cbad03be4574246d22537e45` | 15470 B | 244×226 |
| after-mu-gallery-bars.png | `artifacts/transcripts/journals-showcase-1211/after-mu-gallery-bars.png` | `blake3:a7ccf44d73960c9579986a1b40a15bc986cbe9637e045510053180f3fb7ade91` | 95921 B | 1280×1000 |
| after-mu-gallery-function.png | `artifacts/transcripts/journals-showcase-1211/after-mu-gallery-function.png` | `blake3:772127457ac4f31360c15899261beefed5f309a529bc1369c553d9860963f4f1` | 143838 B | 1280×1000 |
| getting-started.png | `artifacts/transcripts/journals-showcase-1211/getting-started.png` | `blake3:689d2b11004614b37c292191b6c985373b081a6cd20012387a45166d91000181` | 149523 B | 1600×1000 |
| workbench.png | `artifacts/transcripts/journals-showcase-1211/workbench.png` | `blake3:c665caeb76611a5e770abef61e71194cb43aaf6aca0c029a9438a6a62fa3a51b` | 211734 B | 1600×1000 |
| fpl-scrum.png | `artifacts/transcripts/journals-showcase-1211/fpl-scrum.png` | `blake3:3df09690796139854ceefb9bfdbd7001338e6df0c0cbf750c42d61eff8d34235` | 180666 B | 1600×1000 |

All ten `vfs_get` calls returned an MCP `image` block with the declared content id, byte count and dimensions on the local FPL backend.

## Cross-node retrieval

From `pris` over an SSH reverse tunnel to the FPL MCP backend on `agora-one`, `vfs_get` for `artifacts/transcripts/journals-showcase-1211/after-mu-gallery-light.png` returned:

```text
blake3:d55281705fdbf086b918ccbb2625cda1f14ab6303ed395378bec30148aac76b8  image/png  164218 B  1280x1000
c0d309c0b1724ac58c83d74b7651c9bb0028e3f001b2d81612aad91c06470a00  /tmp/journals-crossnode.png
```

The remote SHA-256 matched the manifest exactly. The public OAuth endpoint was not used for this receipt: the host health token carries the previous consent-catalog revision and returns `consent_review_required`; the authenticated loopback identity path was used instead. No token is recorded here.

## Authenticated Jupyter URLs

All URLs require the existing FPL SSO session; no token is embedded.

- [before-mu-gallery.png](https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/before-mu-gallery.png) — `https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/before-mu-gallery.png`
- [after-mu-gallery-light.png](https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/after-mu-gallery-light.png) — `https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/after-mu-gallery-light.png`
- [after-mu-gallery-dark.png](https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/after-mu-gallery-dark.png) — `https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/after-mu-gallery-dark.png`
- [after-mu-gallery-table.png](https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/after-mu-gallery-table.png) — `https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/after-mu-gallery-table.png`
- [after-mu-gallery-narrow.png](https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/after-mu-gallery-narrow.png) — `https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/after-mu-gallery-narrow.png`
- [getting-started.png](https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/getting-started.png) — `https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/getting-started.png`
- [workbench.png](https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/workbench.png) — `https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/workbench.png`
- [Showcase notebook](https://jupyter.fpl.dev/lab/tree/workbench/Showcase.ipynb) — `https://jupyter.fpl.dev/lab/tree/workbench/Showcase.ipynb`

## Mu zoom follow-up

MuPresent 0.4.0 implements X-only zoom for line/time-series, fixed Y by default,
horizontal pan, clamped extent/min span, cursor-anchored zoom, adaptive ticks,
menu-only Auto-scale Y, separate scatter XY opt-in, bars without continuous
zoom, preserved page scroll, hover snapping and visible-window exports.

- Jupyter result: **PASS** — `evidence/mu-zoom-jupyter-1211.json`
- Standalone canonical result: **PASS** — `evidence/mu-zoom-standalone-1211.json`
- Details/links: `evidence/MU-ZOOM-1211.md`
- Browser contract test: `integrations/jupyter/tests/test_mu_zoom_browser.py`

## Visual pass

Every actual workbench notebook has fresh before/after screenshots in `JOURNALS-VISUAL-1211.md`; the Mu numerical waveform and host-theme checks are in `mu-waveform-1211.json`. The VFS manifest is `artifacts/transcripts/journals-visual-1211/v2/attachments.json`.

## Qualification

Showcase and GettingStarted were run on a clean canonical Soil kernel. Targeted summary: **3 passed, 0 failed, 0 blocked** (`evidence/journals-qualification-showcase-1211.json`). Full deployed-root qualification: **34 passed, 0 failed, 3 blocked, 0 invalid** (`evidence/journals-qualification-1211.json`).

| Notebook | Status | Passed | Failed | Blocked |
|---|---|---:|---:|---:|
| `workbench/GettingStarted.ipynb` | passed | 3 | 0 | 0 |
| `workbench/Present.ipynb` | passed | 8 | 0 | 0 |
| `workbench/Showcase.ipynb` | passed | 4 | 0 | 0 |

Showcase outputs: SVG line plot, typed HTML table, `audio/wav` sound, `image/png` screenshot, plus label-safe math in Markdown. Present now carries the same table/JSON/SVG plus actual WAV and PNG examples. No raw HTML boilerplate and no second renderer.

## Boundaries and blockers

- `WorktreeImage` remains blocked: it mutates `journals/loam-worktree-a`; no disposable isolated CAS fixture was used in this pass.
- `SalesPipeline` remains unavailable: no authorized Twenty provider lease/secret was available; no counts were invented.
- The old standalone `MuGalleryLab.html` is a separate self-contained WASM page. It still defaults to WebGPU and keeps permanent Reset/Export buttons, so it is not the canonical SVG-first Present surface. It was left untouched; the canonical Mu evidence is `MuGallery.ipynb`.
- This branch is committed locally but not merged or pushed. The public OAuth retrieval path remains blocked by the stale consent revision until the connector is reauthorized.
- The live static gate passes (`OK 14 journals, 13 inventory notebooks, 11 landing files`). The live deployed-hash check still reports preserved drift for `workbench/Showcase.ipynb`, `workbench/LiveImage.ipynb`, `workbench/MuGallery.ipynb` and `workbench/MuPreview.ipynb`: those deployed copies contain later live outputs and were intentionally not overwritten. Full kernel qualification of the Mu gallery copies passed. The old standalone `MuGalleryLab.html` remains a stale non-canonical page.

