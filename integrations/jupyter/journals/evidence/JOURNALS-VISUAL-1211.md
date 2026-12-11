# Journals visual pass — 2026-12-11

Every actual Getting Started/Workbench notebook was captured before and after the quality pass on the authenticated JupyterLab surface. Blocked, unavailable and source-only cases are labeled; they are not claimed as passes.

VFS manifest: `artifacts/transcripts/journals-visual-1211/v3/attachments.json`  
Manifest CID: `blake3:af1e653689ed434c0988bf27d10ff64482e20ffe8b7a7cc57d7e07885319a2a5`

| Notebook | Before | After | Status | Visual note |
|---|---|---|---|---|
| GettingStarted | `evidence/before-1211/GettingStarted.png` | `evidence/after-1211/GettingStarted.png` | **pass** | concise task onboarding; cached outputs visible; links to Showcase and Workbench |
| Core | `evidence/before-1211/Core.png` | `evidence/after-1211/Core.png` | **pass** | unchanged canonical Soil; fresh rendered run |
| Present | `evidence/before-1211/Present.png` | `evidence/after-1211/Present.png` | **pass** | table, JSON, SVG, WAV and PNG examples visible |
| Signal | `evidence/before-1211/Signal.png` | `evidence/after-1211/Signal.png` | **pass** | computed SVG, two scale values |
| FplScrum | `evidence/before-1211/FplScrum.png` | `evidence/after-1211/FplScrum.png` | **pass** | KPI cards and daily burndown first; raw JSON/config behind disclosure; honest historical gap note |
| RecordsReadonly | `evidence/before-1211/RecordsReadonly.png` | `evidence/after-1211/RecordsReadonly.png` | **pass** | bounded fixture reads first; write/cross-read refusals remain explicitly labeled |
| LiveImage | `evidence/before-1211/LiveImage.png` | `evidence/after-1211/LiveImage.png` | **pass with gap** | shared-image evaluation visible; source/checkpoint gap retained |
| LoamSession | `evidence/before-1211/LoamSession.png` | `evidence/after-1211/LoamSession.png` | **pass with gap** | inspect/call/detach/reconnect visible; arbitrary eval refusal retained |
| MuPreview | `evidence/before-1211/MuPreview.png` | `evidence/after-1211/MuPreview.png` | **pass with gap** | earlier preview transport; superseded by MuGallery |
| MuGallery | `evidence/before-1211/MuGallery.png` | `evidence/after-1211/MuGallery.png` | **pass** | 250 Hz sine/square ±12000, smooth sampling, fixed-Y X zoom, dark/light host inheritance, no duplicate headings |
| Showcase | `evidence/before-1211/Showcase.png` | `evidence/after-1211/Showcase.png` | **pass** | plot-first index, real rich outputs, fresh Mu screenshot |
| SalesPipeline | `evidence/before-1211/SalesPipeline.png` | `evidence/after-1211/SalesPipeline.png` | **unavailable** | labeled unavailable; no lease and no invented counts |
| WorktreeImage | `evidence/before-1211/WorktreeImage.png` | `evidence/after-1211/WorktreeImage.png` | **blocked** | labeled blocked; not executed; dedicated disposable CAS fixture required |
| Workbench | `evidence/before-1211/Workbench.png` | `evidence/after-1211/Workbench.png` | **pass** | rendered landing and curated navigation; originals not moved |
| ContactGraph | — | `evidence/after-1211/ContactGraph.png` | **template** | Source-only template preview; not published. |

Additional visual evidence:

- MuGallery light theme: `after-MuGallery-light.png` (`blake3:f3011bc2b628e269d322faecb315aa7ce2a6f4629729527221a446a8a6807c72`)
- Standalone canonical Mu zoom dark: `after-MuZoomStandalone-dark.png` (`blake3:f6bafdce5c8f2f5d367c0e361e8943b976222afe910ab8a808a747f9b9f8bbda`)
- Standalone canonical Mu zoom light: `after-MuZoomStandalone-light.png` (`blake3:e7e1e522a344de804e378e470cec256c9c5f4bb1c28c7a631376dae142c7d0c7`)

## Numerical Mu waveform checks

Source: `evidence/mu-waveform-1211.json` (actual spec from the executed MuGallery kernel).

- Sine: 96 samples, **−12000..12000 PCM**, 45 positive / 45 negative / 6 zero, 3 cycles at 250 Hz, 32 samples per cycle at 8 kHz.
- Square: 96 samples, **−12000..12000 PCM**, 45 positive / 51 negative, 6 sign transitions — no longer constant at +12000.
- Function: 128 samples, **−12000..12000 PCM**, 60 positive / 60 negative.
- Labels: `sample (8 kHz)` and `amplitude (PCM)`; no redundant decimal tick labels.

## Visual checks

- MuGallery host theme inherits JupyterLab Light and Dark via `--jp-*` variables; the card and plot are dark in dark host, light in light host.
- The implementation intro is one concise paragraph; duplicate per-plot Markdown headings/descriptions were removed.
- FplScrum first output is KPI cards + daily burndown; configuration/provenance/raw JSON are collapsed.
- GettingStarted is task-oriented with cached safe outputs and links to Showcase/Workbench.
- Workbench is a rendered landing index, not a raw Markdown editor; originals remain in place.
- WorktreeImage/SalesPipeline/ContactGraph are clearly labeled blocked/unavailable/template.

## Authenticated URLs

- MuGallery: `https://jupyter.fpl.dev/lab/tree/workbench/MuGallery.ipynb`
- Showcase: `https://jupyter.fpl.dev/lab/tree/workbench/Showcase.ipynb`
- Workbench landing: `https://jupyter.fpl.dev/lab/tree/workbench/Workbench.ipynb`
- FplScrum: `https://jupyter.fpl.dev/lab/tree/workbench/FplScrum.ipynb`
- Standalone canonical Mu zoom: `https://jupyter.fpl.dev/files/artifacts/journals-showcase-1211/mu-zoom-standalone/index.html`
- Screenshot URL pattern: `https://jupyter.fpl.dev/lab/tree/artifacts/journals-visual-1211/after/<Notebook>.png`
- Before URL pattern: `https://jupyter.fpl.dev/lab/tree/artifacts/journals-visual-1211/before/<Notebook>.png`
- Deployed manifest: `https://jupyter.fpl.dev/files/artifacts/journals-visual-1211/attachments.json`

## Verification

- Every listed `vfs_get` returned an MCP image block with matching content id, byte count and dimensions (32/32).
- Full deployed-root qualification: **36 passed, 0 failed, 3 blocked, 0 invalid**.
- Unit/browser suite: **87 tests pass, 12 environment skips**, using an alternate `TMPDIR` because `/tmp` was full.
- LiveImage isolated named-image recovery completed after a broken-pipe child; no other image was mutated.
- Full deployed-root static/live hash verification: **OK — 15 journals, 14 inventory notebooks, 11 landing files**.
- Targeted kernel qualification: **7 notebooks passed, 0 failed, 0 blocked** — GettingStarted 3/3, FplScrum 2/2, RecordsReadonly 3/3, MuGallery 4/4, MuPreview 4/4, Showcase 4/4, Workbench 0 code cells.

