# Journals first cut — 2026-12-11

Branch: `feat/journals-first-class-1211`  
Rubric: `QUALITY-RUBRIC.md` v1.0.0  
Catalog: `catalog.json` v1.2.2  
Scope: actual Getting Started and Workbench notebooks. `ContactGraph` remains a
private source template and is not published as an executable Journal.

## Per-notebook status

| Notebook | Tier | Status | Evidence / blocker |
|---|---|---|---|
| `Showcase` | P0 | pass | plot-first live index; SVG/table/WAV/PNG Present outputs; screenshot CIDs in `SHOWCASE-1211.md` |
| `GettingStarted` | P0 | pass | live qualification; navigation aliases preserved; links to Showcase |
| `Core` | P0 | pass | live qualification; canonical Soil |
| `Present` | P0 | pass | live qualification; typed table/JSON/SVG |
| `Signal` | P0 | pass | live qualification; distinct computed SVG |
| `LiveImage` | P0 | pass with gap | external named image; source load/checkpoint is separate |
| `LoamSession` | P0 | pass with gap | native inspect/call/detach; arbitrary image eval remains unsupported |
| `WorktreeImage` | P0 | blocked | dedicated isolated generation/CAS fixture required; not run against shared image |
| `RecordsReadonly` | P0 | pass | real `soil:records/scan` fixture; writes/cross-reads denied |
| `FplScrum` | P0 | pass | real read-only `fpl/avery/marbles` report |
| `MuPreview` | P0 | pass with gap | canonical Present Comm; superseded by MuGallery for the richer gallery |
| `MuGallery` | P0 | pass | 4 SVG-first cards, 96/160/128 point samples; browser + kernel evidence |
| `SalesPipeline` | P1 | unavailable | no Twenty provider secret/lease; no counts invented |
| `ContactGraph` | P1 | template | private Personal source boundary; no committed data |

## MuGallery before / after

Before: `evidence/mu-gallery.png` showed the deployed MuWebGpuPresent gallery
with blank WebGPU lines, scatter and function marks even though hover could see
data; SVG bars were the only visible marks.

After: `evidence/mu-gallery-1211-light.png`, `...-dark.png`, `...-narrow.png`,
`...-table.png`, `...-bars.png`, `...-function.png`. The gallery uses the
canonical `MuPresent 0.3.0` SVG-first renderer. Browser checks found:

- 4 cards: line 2 paths; scatter 160 circles; bars 8 rects; function 1 path.
- One title/menu; reset/table/CSV/JSON/SVG/PNG/source are inside the menu.
- Hover tooltip visible; click creates a selection ring; table shows 160 rows.
- Light and dark themes; 244 px card inside a 360 px viewport with no horizontal overflow.
- CSV 7,525 B, JSON 25,511 B, SVG 12,767 B, PNG 84,814 B.
- `JOURNALS-QUALIFICATION` Mu run: 2 notebooks passed, 0 failed, 0 blocked.
- WebGPU is not promoted; no blank GPU canvas is claimed.

## Showcase delivery

Actual before/after Mu screenshots, Getting Started and Workbench screenshots were
published to the FPL Desktop VFS under
`artifacts/transcripts/journals-showcase-1211/` with a
`mycelium.transcript.attachments.v1` manifest. `vfs_get` returned all ten as MCP
image blocks with matching content ids, sizes and dimensions; a `pris` cross-node
retrieval matched the manifest SHA-256. Exact CIDs and authenticated Jupyter URLs
are in `SHOWCASE-1211.md`. The Showcase notebook and GettingStarted passed a
clean-kernel qualification (2 passed, 0 failed, 0 blocked).

## Mu zoom follow-up

`MuPresent 0.4.0` replaces free XY zoom on line/time-series with fixed-Y,
X-domain-only zoom and horizontal pan. Auto-scale Y is menu-only; scatter XY is
a separate opt-in; bars have no continuous zoom. Actual Jupyter and standalone
checks passed (`MU-ZOOM-1211.md`).

## Visual pass

Fresh before/after screenshots for every actual notebook, blocked/unavailable/template labels, and the Mu waveform/theme checks are in `JOURNALS-VISUAL-1211.md` and the VFS manifest `artifacts/transcripts/journals-visual-1211/v2/attachments.json`.

## Static gate

`sh integrations/jupyter/journals/ci.sh` runs 82 tests (12 environment skips)
and validates catalog schema, rubric version, source hashes, stable cell IDs,
required quality fields, delivered inventory and navigation aliases.

## Shared-image operational note

While validating the richer Soil library, one probe against the existing
`journals-mu` external image exceeded the image runtime's bounded response
buffer and exited its child process. The daemon was restarted from the same
spore (`/tmp/image-picker-tests/marbles-live`) and the fresh image was reloaded
with the new library. No other image, notebook, Records book or user file was
touched. The final clean kernel run and browser evidence above were produced
after that recovery.
