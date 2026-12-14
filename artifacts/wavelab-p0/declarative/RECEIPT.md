# WaveLab declarative refactor — versioned wave/Mu libraries

Date: 2026-12-12 (Agora One lane `journals-wavelab-declarative-1212`)  
Marbles: `journals-wavelab-declarative-1212` (coordinates with P0 `journals-wavelab-p0-interaction-1212`)  
Branch: `feat/journals-wavelab-p0-interaction-1212`  
Code commit: `0296c8f` (builds on P0 interaction commit `a3cc5be` and evidence `0c29e5d`)  
Base: `82b5e10`

## What changed

The previous notebook repeated the portable scene, probe, controls, units, clock,
buffers and renderer contract in the live cell. The refactor moves those into
versioned, composable Soil libraries and leaves only visible scientific
overrides plus one generic presentation call.

Actual supported syntax (no compiler changes, no speculative macros):

```soil
(defun wavelab/wavelength () 0.02)
(defun wavelab/separation () 0.08)
(defun wavelab/speed () 0.10)

(mu/field
  "WaveLab · live GPU analytic field"
  (waves/interference-live
    (list
      (list :wavelength (wavelab/wavelength))
      (list :separation (wavelab/separation))
      (list :speed (wavelab/speed)))))
```

- `lib/waves.soil` **1.1.0** owns `waves/interference-live`,
  `waves/interference-scene`, typed parameter declarations/defaults, source
  geometry, equations, units, probe, model metadata, animation clock and
  compact buffers.
- `lib/mu_api.soil` **1.2.0** owns generic `mu/field` and
  `mu/animation-output`; it emits the reactive bundle and output routing.
- Advanced overrides use the same association-list record: `:grid`, `:domain`,
  `:fps`, `:duration`, `:amplitude`, `:regularization`, `:display-min`,
  `:display-max`, `:probe-time`, `:probe-grid`, `:probe-domain`. Omitted keys
  keep library defaults.
- Equations/units and default reproducibility remain visible in the notebook
  markdown. No simulation clock, event router, buffer management or renderer
  internals remain in notebook code.

## Before/after executable source

| Measure | Before | After |
|---|---:|---:|
| executable code cells | 2 | 2 |
| executable source lines | **53** | **9** |
| nonblank lines | 51 | 9 |
| source characters | **3,249** | **315** |
| reduction | — | **83.0% fewer lines / 90.3% fewer chars** |

Full before/after source is in `source-before.soil` / `source-after.soil` and
the VFS manifest. The before source is the actual prior `WaveLabLive.ipynb` live
cell; the after source is the current executable code.

## Numerical correctness

Old deployed scene probe vs new declarative default scene probe:

- provider: `soil:waves@1.0.0` → `soil:waves@1.1.0`
- probe points: 25
- **max absolute error: 0.0** (exact match)
- model: `two-source-interference@1`, `wgsl-fragment`, `λ=0.02 m`, `c=0.10 m/s`, `ε=0.005 m`
- library contracts: `(true true true)` for public waves, declarative experiment, and legacy-default regularization equivalence.
- `tend context --check`: OK; `tend.lock.json` sha256 `1855d70b1bad22fbe3e0cc32c0f16245de2c6ea38b37fd4cd4c3bc12f9c0ba6f`.

The explicit `waves/interference-sum-with` helper preserves the legacy 0.005 m
default clamp while allowing the declarative scene's probe to use the same
regularization value as the fixed WGSL shader.

## Parameter and animation performance

Measured on the isolated authenticated JupyterLab preview with the new context
and the P0 local-first runtime. No shared kernel restart.

| Runtime | local input→paint p95 | p99 | frame p95 / p99 | long tasks during drag | long tasks after release | DOM rebuilds | authoritative requests |
|---|---:|---:|---:|---:|---:|---:|---:|
| Chromium `159.0.8154.6`, WebGPU NVIDIA `ampere` hardware | **17.2 ms** | 17.9 ms | **16.7 / 16.8 ms** | **0** | **0** | **0** | **1** |
| WebKit `2388`, actual Canvas2D fallback | **45 ms** | 51 ms | 17 / 18 ms interactive | **0** | **0** | **0** | **1** |

Both remain under the P0 target of local p95 <50 ms; Chromium remains at 60 fps.
Remote Loam compute/transport was decoupled from the interaction: **111.2 ms**
for the single authoritative WebGPU request and **94 ms** for WebKit. The old
deployed baseline still showed only 5 surviving input events and 2 DOM rebuilds
during the same kind of drag. Parameter changes (`λ=0.020→0.035 m`) updated the
scene and probe; the new default probe exactly matched the old values.

## Tests

- Targeted final suite: **22 tests OK, 1 skipped**.
- Full `integrations/jupyter/tests`: **140 tests OK, 25 skipped**.
- `integrations/jupyter/journals/verify.py`: **OK 21 journals, 20 inventory notebooks, 11 landing files**.
- Library contract: **true true true**.
- `tend context --check`: OK.
- Logs: `tests-all-final.log`, `tests-targeted.log`, `tend-context-check.log`, `test-mu-present.log`.

## VFS evidence (authorized Desktop `fpl`, principal `avery@fpl.dev`)

Manifest: `vfs://fpl/artifacts/journals/wavelab-declarative-1212/VFS-MANIFEST.json`  
Manifest content id: `blake3:12b35b387dbdb9f9f39a605e845b5cdb47e8683d4c9e938172ea985b4ee38527`  
Attachments: `vfs://fpl/artifacts/journals/wavelab-declarative-1212/attachments.json`  
Attachments content id: `blake3:ad4f55ea1c32db40a5a128ac416d757424db6149c538ac3aa2180df70406261a`  
Notebook: `https://jupyter.fpl.dev/lab/tree/workbench/WaveLabLive.ipynb`

| Artifact | Content id | Role |
|---|---|---|
| `source-before.soil` | `blake3:9f0f347a50333612c898ab5a667291dc96394c31d6fd5f8ae4c485921190aba4` | old executable source |
| `source-after.soil` | `blake3:68904dd8da97bd7210df8c7bec628acab5ece84a8b3bf584d94eeba22f2cc7ca` | new executable source |
| `line-counts.json` | `blake3:8ef80b23ddc80ef16154a47c8da07a15b5a411b4be2f243afb4113f9f8e2b415` | before/after line/char counts |
| `performance-summary.json` | `blake3:63ecff8e9c0fb57017ebb8d32f2129ba4216acadf4938fadfcab91d942c9fa21` | WebGPU + WebKit metrics |
| `numerical-equivalence.json` | `blake3:9bd6042e36bea7fe966ae29fb3c43968f58b08297febd3eb8c2d7daf1a960466` | old/new probe equivalence |
| `source/waves.soil` | `blake3:08e7083eb9b5ff0f14fa6a375cb8d07768103d6eb019b466c77e6267ecd55253` | waves 1.1.0 source |
| `source/mu_api.soil` | `blake3:8bb358dfeb05883e42795b47c4dd5ae6d7c5c63526b737a3c0502c6a15b3dcdd` | mu/api 1.2.0 source |
| `source/WaveLabLive.ipynb` | `blake3:62d954a0436a6797ae6773c008262ba1b516301d3783763ade78772d05a3852b` | declarative notebook source |
| `source/tests-waves.soil` | `blake3:a75d4a962ca287b41fb9a3a61659f54bac4c558cdb5034ce0c2b0963e5660489` | library contract tests |
| `source/test_mu_present.py` | `blake3:9a37045dca0bd9eb10e132c1aea31826fa6bf2f660ef951474e7caa3e662da91` | Mu/library tests |
| `source/test_mu_reactive.py` | `blake3:2f94a99dc52f323baa66cb868512e3dc379ee12503fb29ed3c4770328cd42cb4` | declarative notebook tests |
| `source/tend.lock.json` | `blake3:6220ba04b3dafb0e38909965928dc208fd4d11e8079b43679f3a0a4ec252b230` | regenerated Tend lock |
| `source/tend.context.soil` | `blake3:cf335e99f4949a74570aa54737152bc0e7ba78122a1a274db914002e0d774ba6` | regenerated context |
| `after-declarative-before-drag.png` | `blake3:6cd5fae093f904ffa744f601bb6d25e693774973295e5821275c36b71c00f2b4` | actual declarative browser before drag |
| `after-declarative-after-drag.png` | `blake3:01b0725c967414751c37094068a07dc1437156f5865106893f0af4ab4084ca8b` | actual declarative browser after drag |
| `after-declarative-interaction.mp4` | `blake3:cb70ed795b4aec020bab043046d53f22d20bbb921d523b45ca2f436ae83a0c47` | screen recording |
| `after-declarative-interaction.webm` | `blake3:7d05b9b98df27a84e639085e3c5325136cac679f91211e077064f9da8ec569fb` | raw recording |
| `tests-all-final.log` | `blake3:5821c6724535f43b7a558ad588b71c8267262870d30f73796e89c9914210bf4f` | full suite final |
| `tests-targeted.log` | `None` | targeted final |
| `tend-context-check.log` | `blake3:52cbe963adc256f690a37abaaa355584c588c0bba3ee261869e6684679c1335d` | Tend context check |

Transcript prefix `vfs://fpl/artifacts/transcripts/journals-wavelab-declarative-1212/`:

| Attachment | Content id |
|---|---|
| `after-declarative-before-drag.png` | `blake3:6cd5fae093f904ffa744f601bb6d25e693774973295e5821275c36b71c00f2b4` |
| `after-declarative-after-drag.png` | `blake3:01b0725c967414751c37094068a07dc1437156f5865106893f0af4ab4084ca8b` |
| `after-declarative-interaction.mp4` | `blake3:cb70ed795b4aec020bab043046d53f22d20bbb921d523b45ca2f436ae83a0c47` |
| `after-declarative-interaction.webm` | `blake3:7d05b9b98df27a84e639085e3c5325136cac679f91211e077064f9da8ec569fb` |
| `line-counts.json` | `blake3:8ef80b23ddc80ef16154a47c8da07a15b5a411b4be2f243afb4113f9f8e2b415` |
| `numerical-equivalence.json` | `blake3:9bd6042e36bea7fe966ae29fb3c43968f58b08297febd3eb8c2d7daf1a960466` |
| `performance-summary.json` | `blake3:63ecff8e9c0fb57017ebb8d32f2129ba4216acadf4938fadfcab91d942c9fa21` |

## Coordination and limits

- Continues the P0 interaction branch; P0 local-first/stale-safe behavior is
  preserved. No shared kernel restart, production promotion or push is claimed.
- No compiler change and no new macro system was introduced; the refactor uses
  existing `defun`, association lists, `field`, `let`, and library functions.
- The notebook's parameter cell remains ordinary Soil definitions because the
  kernel's pure reactive bridge substitutes those definitions on re-execution.
  Scientific defaults, controls, model/probe/clock/buffer construction and
  presentation routing are library-owned.
- `waves/angular-frequency` retains its historical behavior; the declarative
  scene computes the shader/probe model's `omega = k * c` explicitly.
- The founder eval/RL crate backport remains separate `journals-eval-rl-crate-backport`.
