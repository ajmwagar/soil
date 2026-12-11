# Mu zoom contract — 2026-12-11

Renderer: **MuPresent 0.4.0**  
Canonical implementation: `integrations/jupyter/mu_present.py`  
Browser checks: `integrations/jupyter/tests/test_mu_zoom_browser.py`

## Contract

- Line/time-series: fixed Y domain; Ctrl/⌘+wheel and two-finger pinch zoom X only; horizontal drag and Left/Right pan X; cursor/pinch midpoint anchors the zoom.
- Clamp: X stays inside the full data extent and never collapses below 1% of the full span. Reset restores the full X range and base Y.
- `Auto-scale Y` is an ellipsis-menu action only. It recomputes Y from points in the visible X window without changing X.
- Scatter: X-only by default. `Enable XY zoom (scatter)` is a separate menu opt-in.
- Bars/histograms: no continuous zoom or pan; plain wheel keeps page scroll.
- Ordinary wheel/trackpad scrolling is not consumed. Only Ctrl/⌘+wheel (including trackpad pinch) zooms the chart.
- Hover snapping, click selection, keyboard, touch, CSV/JSON visible-scope export, SVG/PNG export, and the clipped plot area are preserved.
- No canvas scaling and no vertical displacement in line/time-series mode.

## Actual JupyterLab test

Surface: authenticated JupyterLab (local IPv6, token not recorded). Notebook: `_mu_zoom_check_1211.ipynb`. Result: **PASS**.

| Check | Result |
|---|---|
| Line X zoom | Y domain `-13887.6..13917.6` unchanged; X `-2.850..97.850` → `5.542..91.137` |
| Horizontal pan | Y unchanged; X `12.255..97.850` |
| Auto-scale Y menu | X unchanged; Y `-2545.4..13077.4` |
| Bars | continuous zoom prevented: `False`; view unchanged: `True` |
| Scatter XY opt-in | X-only Y invariant: `True`; after menu opt-in Y changed: `True` |
| Page scroll | plain wheel prevented `False`; view unchanged `True` |
| Export scope | CSV rows `166` of `192` visible-window rows |

Evidence screenshot: `integrations/jupyter/journals/evidence/mu-zoom-jupyter-1211.png` (161209 B).

## Standalone canonical test

Surface: standalone page served by the existing Jupyter host /files path  
Page: `artifacts/journals-showcase-1211/mu-zoom-standalone/index.html`  
Result: **PASS**.

- X zoom: Y `-13887.6..13917.6` invariant; X `-2.850..97.850` → `5.542..91.137`.
- Horizontal pan: Y invariant; X changed to `12.255..97.850`.
- Auto-scale Y: X invariant; Y changed to `-2545.4..13077.4`.
- Plain wheel: prevented `False`; view unchanged `True`.
- Evidence screenshot: `integrations/jupyter/journals/evidence/mu-zoom-standalone-1211.png` (57295 B).

## Authenticated links

- Jupyter MuGallery: `https://jupyter.fpl.dev/lab/tree/workbench/MuGallery.ipynb`
- Jupyter zoom evidence: `https://jupyter.fpl.dev/lab/tree/artifacts/journals-showcase-1211/mu-zoom-jupyter-1211.png`
- Standalone canonical zoom page: `https://jupyter.fpl.dev/files/artifacts/journals-showcase-1211/mu-zoom-standalone/index.html`

## VFS evidence

Manifest: `artifacts/transcripts/journals-zoom-1211/attachments.json`  
CID: `blake3:00ea37e5cea2267ea527c024f9863904f1a6e914c6de22ab28c9d9e4e60772b6`

| Image | VFS path | CID | Dimensions |
|---|---|---|---|
| jupyter-mu-zoom.png | `artifacts/transcripts/journals-zoom-1211/jupyter-mu-zoom.png` | `blake3:83b01ff0ab553f34815cf439513538532ba6066ed509e2e9493208d91d9962d2` | 1280×1000 |
| standalone-mu-zoom.png | `artifacts/transcripts/journals-zoom-1211/standalone-mu-zoom.png` | `blake3:2829b83fabe263cacc18fb6428d474f2bfe1125b92da6c1d28c5d29c2b10ea1d` | 1000×800 |

Both `vfs_get` calls returned MCP image blocks with matching content ids, sizes and dimensions.

## Notes

- The old standalone `MuGalleryLab.html` remains a separate WebGPU-first page with permanent reset/export controls; it is not the canonical renderer. The new standalone page above embeds the same canonical MuPresent 0.4.0 ESM.
- The deployed `MuGallery.ipynb` copy was not overwritten; it contains later live outputs. Source metadata and catalog now record MuPresent 0.4.0.
- Public OAuth retrieval remains dependent on connector reauthorization; no token is recorded here.

