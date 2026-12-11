# Journals continuous hover, data/stats library and evidence — 2026-12-11

Task lineage: `soil-mu-ui`, `journals-tend-package-context`,
`journals-data-library-1211`, `journals-continuous-hover-1211`.

## Revision

```text
repo       /home/ajmwagar/src/fungOS/soil
worktree   /home/ajmwagar/work/journals-reattach-symbolic-1211
branch     feat/journals-reactive-hard-timeout-1211
base       dd1306bbb9a40e0b2a956c70367830f120c8bc8a
hover       bbe4be4 journals: pixel-sweep Mu hover in real Chromium CSS
library     310ba1e journals: add versioned data/stats Tend library and docs
release    /home/ajmwagar/work/release-integration-1211 (local; no push credential)
```

The existing isolated worktree at `dd1306b` was continued. No branch was
rewritten and no broad Jupyter/image restart was performed. The shared
`journals-mu-tend` image was left untouched; the new DataLab proof used the
separate isolated image `journals-data-1211`.

## 1. Continuous hover pixel sweep

`integrations/jupyter/tests/test_mu_zoom_browser.py` now injects the real
anywidget CSS into the standalone Chromium harness. This matters: before the
injection the SVG custom property `--mu-muted` resolved empty, so the crosshair
computed to `stroke: none` and a DOM-only test could pass while nothing painted.
The new test sweeps actual screenshots in a 7 px strip at the snapped x for 26
interior positions, clears hover, captures the baseline strip, and requires
changed pixels every time.

```text
test_line_hover_pixel_sweep_draws_crosshair_at_every_interior_x ... ok
MuZoomBrowserTest: 15 tests OK
Full Journals suite: 120 tests OK, 24 skipped
```

Live authenticated SignalLab hover screenshot:
`artifacts/transcripts/journals-final-evidence-1211/signallab-hover-dark.png`
(1440x1200). Sweep receipt:
`artifacts/journals-continuous-hover-1211/live-hover-pixel-sweep.json`
(`cards=2`, all five sampled fractions had `tipVisible=true`, cleared outside).

## 2. Versioned libraries and docs

Added `lib/data.soil` 1.0.0 (`soil:data@1.0.0`) with sum/count/mean/variance/
stddev/rms/min/max/range/median, typed `soil.data.summary.v1`, stable
`data/rows`, and bounded equal-width `soil.data.histogram.v1`.
`lib/mu_api.soil` now composes a typed histogram through `mu/histogram`; the
low-level Mu contract is unchanged.

The canonical Tend path is:

```text
journals-runtime.tend.soil
  -> tend.lock.json (schema tend.lock.v1)
  -> tend.context.soil (tend.context.v1, data-only, canonical loader)
```

`lib/data.soil` is a root member in the same verified context as
`lib/signal.soil`, `lib/mu.soil`, `lib/mu_api.soil` and `lib/math.soil`.
There is no notebook-only loader, copied package body or second resolver.
Package manifest: `packages/data/tend.soil`. Docs:
`docs/libraries/{README,signal,mu,math,data}.md`.

Two real defects were found and fixed by the library contract:

- an empty histogram bin returned `nil`, and `(length nil)` is a typed error;
  `data/bin-count` now counts recursively without `length`;
- the last inclusive bin could drop the observed maximum through floating
  `lo + width` error; the last bin now uses the exact observed maximum.

`lib/tests/data.soil` covers both regressions. Worktree Tend gates:

```text
TEND-PACKAGE-OK clean=/tmp/tend-package.VJUFKt/app
TEND-NATIVE-DIGEST-OK canonical-ms=50 big-ms=49
```

## 3. Live isolated DataLab proof

Notebook source: `integrations/jupyter/journals/DataLab.ipynb`.
Live isolated copy: `_repro/DataLab-data-iso-1211.ipynb` in the authenticated
Jupyter root, kernel `soil-mu-data-1211`, image `journals-data-1211`.

```text
cards=1  errors=0  controls: histogram bins=8, window=8 ms
real control event: histogram bins 8 -> 12
after: 12 bar samples, status ready, errors=0
```

The stable `workbench/DataLab.ipynb` deployment is **not claimed** in this
receipt. The shared `journals-mu-tend` image was returning one evaluation
result behind after the context load and retaining an old parse error; the
source was therefore qualified only in the separate isolated image. This is a
gap, not a deployment claim.

## 4. Native LaTeX

MathLab ran in an isolated authenticated workspace with the symbolic kernel:

```text
MathJax nodes=4  errors=0
```

Engine-derived equations `f(x)=1-3x+x^3`, `f'(x)=-3+3x^2`, `f(2)=3` and the
reactive Mu f/f' widget were captured in light and dark. LaTeX remains
engine-derived and transport-checked; no raw TeX execution was added.

## 5. Published transcript images

Manifest: `artifacts/transcripts/journals-final-evidence-1211/attachments.json`
(`blake3:e189f8883d4b64e3a8ef02ad1f812e3b74dc7e54f000d7cd855c332eb9140ef1`).
All nine `vfs_get` calls returned MCP `image` content blocks with matching
content IDs, dimensions, byte counts and SHA-256 values; the manifest principal
is `avery@fpl.dev`, Desktop `fpl`, `shared: true`.

| id | path | content id | pixels | bytes | sha256 |
|---|---|---|---:|---:|---|
| datalab_bins12_dark | `artifacts/transcripts/journals-final-evidence-1211/datalab-bins-12-dark.png` | `blake3:ed43c5a4743a38393870b05a1a691bb954ef36370b5965692fe77247aa2f28b7` | 1440x1400 | 112375 | `c21b3f2797a35f64806859f8dd146e9bc436da932ec80d56f40092327e25cc25` |
| datalab_dark | `artifacts/transcripts/journals-final-evidence-1211/datalab-dark.png` | `blake3:21862c9d792f9d115fad834d2f9b404b5d7d1694f27ba89558e3d3bfb948afb9` | 1440x1300 | 109466 | `1ba419c6bdabd34626f3a2737b7094160b4669eedd3d7b737e0b272d9696d665` |
| datalab_initial_dark | `artifacts/transcripts/journals-final-evidence-1211/datalab-initial-dark.png` | `blake3:e0277ab4b28193960ea553be6f1beb9006b8d108d7d195d674a5675a7d9e510d` | 1440x1400 | 112858 | `c32ca84ca8e0b8f020a82f50f363fbbb54bdd556e1df3ad3eab1e578b06d5443` |
| datalab_light | `artifacts/transcripts/journals-final-evidence-1211/datalab-light.png` | `blake3:b5a8138822f0422561e27d6251055b7e1a62c2ff5480673171f590c3b9c3fe27` | 1440x1300 | 95353 | `cdf1f95cce28ca67dc8562b13c41e499e3748d9b126541785ae75b85181f3199` |
| mathlab_latex_dark | `artifacts/transcripts/journals-final-evidence-1211/mathlab-latex-dark.png` | `blake3:a175231b9ed515d255877cda614dfb7cd9e1a82d7b1ada8df4f6a629e12118e8` | 1440x1300 | 138254 | `d63d558bd2c99696f6eaea1ba95cd751bf5ad64cf7a7790f296f5d1c6b8eb0e4` |
| mathlab_latex_light | `artifacts/transcripts/journals-final-evidence-1211/mathlab-latex-light.png` | `blake3:84d45188163ea68e286cd90f088d7ba422824c6438a5783e46baf6867a2e5a05` | 1440x1300 | 124561 | `4aad4b00f1c41077647c1a776564379637461ca821a5343b90384dcf705e43f7` |
| mathlab_plot_dark | `artifacts/transcripts/journals-final-evidence-1211/mathlab-plot-dark.png` | `blake3:554528c6d1de9db09a8eca239fe8bfa87b08e38dcb4868e8079095cf9ab41768` | 1440x1200 | 114594 | `734107a313a7396778af49fd7173fbe29f286c9c51693aaa9207070a6281fc19` |
| mathlab_plot_light | `artifacts/transcripts/journals-final-evidence-1211/mathlab-plot-light.png` | `blake3:8b2ca754f7155a42fee8060188d4a75a5a48660e4c246e50108873110ee04edf` | 1440x1200 | 106210 | `d9eb139e3e5620b812eaa9ce69ef04a4a9c2b4142e5c28214b861d9252a00313` |
| hover_signallab_dark | `artifacts/transcripts/journals-final-evidence-1211/signallab-hover-dark.png` | `blake3:8668f93ec2ae6aa87503ce3c53a8e96ed1adea94b5fe9bab627c09591afda874` | 1440x1200 | 174703 | `f7f54cb6b0391b99ac903e2b097ff9432bcfa8623c5322d9600db2edcc948f47` |

## 6. Boundaries

- No stable workbench DataLab deployment is claimed; the isolated image proof
  is recorded as a gap.
- No push/PR credential exists in this lane. The release lane is updated
  locally only.
- The shared user SignalLab/MathLab sessions and the shared Mu image were not
  restarted or reset.
