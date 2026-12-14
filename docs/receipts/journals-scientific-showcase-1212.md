# Journals scientific showcase — first bounded cut (ChaosLab + WaveLab)

Date: 2026-12-12 (Agora One lane `journals-scientific-showcase-1212`)  
Marbles epic: `journals-scientific-showcase`  
Child tasks: `soil-3egi` (numerics/ChaosLab), `soil-aicv` (waves/WaveLab + heatmap),
`soil-yt8r` (evidence/VFS/receipt)

## Revision

- Base: `bc9883e` (`release/tend-runtime-journals-1211`)
- Branch: `feat/journals-scientific-showcase-1212`
- Code commit: `e33be4e` — `journals: add ChaosLab/WaveLab and portable scalar-field Mu heatmap`
- Isolated worktree: `/home/ajmwagar/work/journals-scientific-showcase-1212`
- No broad Jupyter restart, no shared-image reset, no user notebook mutation.

## Delivered

### Reusable, versioned Soil libraries

- `lib/numerics.soil` 1.0.0 / `soil:numerics@1.0.0`
  - classical RK4 over ordinary Soil state lists;
  - Lorenz-63 vector field and bounded trajectories;
  - phase projections, measured initial-condition separation and `log10`;
  - known harmonic-oscillator solution, convergence helper and regression reference;
  - full-precision scalar trig/sqrt plus bounded fast field-sampling variants.
- `lib/waves.soil` 1.0.0 / `soil:waves@1.0.0`
  - analytic standing waves;
  - two-source cylindrical interference with explicit `1/sqrt(r)` spreading;
  - generalized typed scalar field (`soil.field.scalar.v1`);
  - normalized far-field double-slit intensity.
- `lib/mu_api.soil` 1.1.0 adds generic `mu/xy-lines` and `mu/heatmap`.
- `lib/mu.soil` 2.1.0 / `soil:mu/present@2.1.0` advertises the scalar-field
  heatmap capability.
- Both libraries have Tend package manifests under `packages/numerics/` and
  `packages/waves/`, executable contract tests and library docs.
- `journals-runtime.tend.soil`, `tend.lock.json` and `tend.context.soil` are
  regenerated. `tend context --check` passes against the canonical loader.

### Generic Mu/Present scalar-field renderer

`integrations/jupyter/mu_present.py` is now `MuPresent 0.6.0`. It adds a generic
heatmap path for `soil.mu.plot.v1` with a typed `field` record:

- discrete SVG cells with a Viridis-style colour scale and labelled value bar;
- axes, units, source-on-demand and existing CSV/JSON/SVG/PNG export;
- hover reads the actual field cell and click emits a typed field event;
- no continuous zoom for a discrete field, no WebGPU path and no notebook-specific
  JavaScript special case.

The generic renderer contract is covered by `integrations/jupyter/tests/test_mu_present.py`
and the real-Chromium `test_heatmap_paints_typed_cells_and_hover_reads_value` in
`test_mu_zoom_browser.py` (625 painted cells, hover value, click event, no zoom).

### Journals

- `ChaosLab.ipynb` — Lorenz-63 RK4 phase portrait, measured log-separation panel
  and typed table. Default: sigma 10, rho 28, beta 8/3, dt 0.1, 150 steps,
  initial dx = 1e-3. Units and assumptions are explicit.
- `WaveLab.ipynb` — analytic two-source interference heatmap, standing-wave
  profile and double-slit intensity. Default: lambda 0.02 m, c 0.10 m/s,
  source separation 0.08 m, t 0.35 s, bounded 25x25 field.
- Source links:
  - `https://jupyter.fpl.dev/lab/tree/workbench/ChaosLab.ipynb`
  - `https://jupyter.fpl.dev/lab/tree/workbench/WaveLab.ipynb`
- Actual executed copies were produced from the custom isolated kernel and
  deployed to the same local preview paths. This is a local preview deployment,
  **not** a claim of stable production promotion.

## Actual live browser verification

Surface: authenticated live JupyterLab preview, workspace created per run,
kernel `soil-mu-sci-1212`, isolated image `journals-sci-1212`.
No shared `journals-mu-tend` restart and no existing user session touched.

ChaosLab:

- 2 Mu cards / 3 typed controls / 0 cell errors.
- Initial table: final separation `0.1400254877063815` at rho 28.
- Real rho control event (28 -> 35): final separation `21.41134543117444`;
  table changed and phase marks changed.
- Screenshots: `chaoslab-light.png`, `chaoslab-dark.png`,
  `chaoslab-rho35-dark.png`.

WaveLab:

- 3 Mu cards / 3 typed controls / 625 painted heatmap cells / 0 cell errors.
- Initial field: `z=[-1.9087604160776581, 0.6538942307221997]`.
- Hover on an actual cell returned `normalized amplitude: 5.1e-16`.
- Real wavelength control event (0.02 -> 0.03 m): field range changed to
  `[-0.8227344508676825, 0.4588744588722698]`, first cell fill changed.
- Screenshots: `wavelab-light.png`, `wavelab-dark.png`,
  `wavelab-hover-dark.png`, `wavelab-wavelength30-dark.png`.

Machine-readable browser transcript:
`/home/ajmwagar/artifacts/journals-scientific-showcase-1212/live-browser.json`.

## Tests

- `sh integrations/jupyter/journals/ci.sh` via the qualified preview venv:
  **123 tests OK, 24 skipped**; static verify **OK 19 journals, 18 inventory
  notebooks, 11 landing files**. Log: `logs/journals-ci.log`.
- `lib/tests/numerics.soil`: **true** (`logs/numerics-contract.log`).
- `lib/tests/waves.soil`: **true** (`logs/waves-contract.log`).
- Generic Tend package gate: **TEND-PACKAGE-OK**
  (`logs/tend-package.log`).
- `tend context --check`: OK against the canonical loader.

## VFS evidence

Authorized Desktop `fpl`, principal `avery@fpl.dev`.

Transcript attachment manifest:

```text
vfs://fpl/artifacts/transcripts/journals-scientific-showcase-1212/attachments.json
blake3:6d3baba6aedb66ebd7264454f7b52ea1681ad912bc38778636c5eaa2d608e34b
```

All seven transcript images were retrieved through the authenticated Mycelium MCP
`vfs_get` tool; the returned MCP image blocks matched the published SHA-256 and
dimensions. Verification: `mcp-vfs-verification.json`.

Full-resolution PNGs (1440x1500 Chromium captures):

| Attachment | VFS content id |
|---|---|
| chaoslab-light.png | `blake3:50917cb6d1036a0fc4e997a82010b62a4079b2b389a7ef9502a6c63cf7bcc2aa` |
| chaoslab-dark.png | `blake3:5f1e1804fa3adb8adc9cb9518151761a8e3ea10bb8b15ff43dccc04fb7e42d61` |
| chaoslab-rho35-dark.png | `blake3:cbb3418fd8618923d697240dfdead9ebe886e30c8afcc2921820da3101db27ac` |
| wavelab-light.png | `blake3:4481e4b952fb5eb8afb5772e24057a0b60e2efe016fad141f7fcaf46ac5b8b5d` |
| wavelab-dark.png | `blake3:9dade23be9230db12012d79aca8e3c80dc7d814f155c7aa2abe4d5ca952b33ad` |
| wavelab-hover-dark.png | `blake3:1d37ff5b8bc2e9d816f5b2b3cde8ec6febde4e7ac44ce5caa8929a32c580a295` |
| wavelab-wavelength30-dark.png | `blake3:5dc9e525d133d75b23bde37c407dbc3c4cf58bdb782140cb144f84166ff78a9b` |

The remaining test logs, executed notebooks, browser transcript and this receipt
are published under `vfs://fpl/artifacts/journals-scientific-showcase-1212/`
with an `artifacts/journals-scientific-showcase-1212/VFS-MANIFEST.json` listing
the exact CIDs.

## Honest limits

- WaveLab is a linear scalar wave model with cylindrical spreading, not a
  nonlinear fluid/CFD solve. Its 25x25 field is deliberately bounded for the
  live image evaluation budget; the generic renderer is not a high-resolution
  field engine.
- CPU only. No GPU renderer is used or claimed.
- The custom kernel spec/image in this receipt is an isolated local qualification
  lane; stable production deployment and app-owner catalog promotion are not
  claimed.
- No Python simulation shortcut, second resolver, or notebook-specific renderer
  was added. Computation and field generation stay in Soil.
- Infrastructure/observability dashboards are explicitly deferred to a separate
  lane.
