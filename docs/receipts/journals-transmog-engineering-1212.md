# Transmog engineering workbench — rich DFM first cut

Date: 2026-12-12
Task: `journals-transmog-engineering-workbench` (parent `journals-scientific-showcase`)
Branch: `feat/journals-transmog-engineering-1212`
Base: `e959f68` plus the earlier engineering commit, revised after founder clarification.

## Direction change

The first cut created a separate `lib/engineering.soil`, `packages/engineering`
and a bracket-specific validation formula. That was the wrong shape. This
revision removes those libraries and treats **Transmog as the canonical
engineering SDK**.

- One package: `packages/transmog` → `journals-transmog@0.1.0`.
- It is a reader/composition package only; it contains no CAD, mesh, DFM, CAM,
  FEA or CFD algorithm.
- It consumes the actual cached Transmog JSON; it does not invent a new schema or
  provider interface.
- No Transmog-specific WIT/Spore/IPC exists in the inspected source. The only
  generated capability bindings in this workspace are Soil VFS/records/HTTP, so
  the package uses the existing filesystem/VFS seam and ordinary JSON.
- The generic Mu adapter stays inside the existing `mu_trajectory3d` 3D engine;
  the only addition is marker/selection presentation.

## Actual Transmog source calls

The export harness is retained in the VFS evidence tree. It calls:

- `DesignDocument::from_ron` / `doc.validate()`
- `transmog_kernel::assembly::assemble`
- `Solid::geometric_properties` (exact B-rep when available)
- `transmog_pipeline::rollback::recognize`
- `transmog_pipeline::manufacturing::ManufacturingView::from_recovered`
- `transmog_dfm::analyse_process_with_view` with
  `ToolingProfile::taig_default()` and
  `ProcessProfiles::mtk_2026_6_0_without_turning()`
- `transmog_dfm::rule_family`
- `transmog_dfm::wall::analyse` with `WallMethod::Ray`
- `Recovered.steps[].surfaces` for face/patch/role/kind/radius/centroid/normal/area
- `black_book::materials::density_kg_per_m3` + `mass_kg`

The actual **process-specific** DFM passes are inside
`analyse_process_with_view`; this report exercised the drilling, milling and
access families. Turning was not applicable to this part.

## Benign enclosure coupon

A single Al 6061 enclosure/mounting coupon, 60 × 60 × 10 mm base with a raised
boss, two through bores, a blind bore and a rectangular wiring pocket:

| Feature | Recovered kind | Summary | Surfaces |
|---|---|---|---:|
| `feature-0` | boss | ⌀16.00 × 5.00 | 1 |
| `feature-1` | bore | ⌀12.00 × 10.00 through | 0 |
| `feature-2` | pocket | 12.00 × 20.00 × 4.00 deep | 5 |
| `feature-3` | bore | ⌀5.50 × 7.00 blind | 1 |
| `feature-4` | bore | ⌀4.00 × 10.00 through | 0 |

Measured geometry: **34622.364526613404 mm³**, **0.0934803842218562 kg**,
`ExactBrep`, 1764 triangles, 880 vertices, bbox 60 × 60 × 15 mm. The ray wall
field is 3.454–15.793 mm at vertices (triangle samples 3.0–60.0 mm).

## Real DFM results

Verdict: **blocked**. 1 blocker, 2 warnings, 1 note.

| Rule | Severity | Family | Feature | Measured | Limit | Basis |
|---|---|---|---|---:|---:|---|
| `sharp-internal-corner` | blocker | milling | `feature-2` pocket | 0.000 | 0.500 mm | geometric |
| `non-standard-hole-diameter` | warning | drilling | `feature-3` blind bore | 5.500 | 5.000 mm | MTK practice default |
| `flat-bottom-hole` | warning | drilling | `feature-3` blind bore | 0.000 | 0.000 mm | geometric |
| `setup-count` | note | access | — | 2 | 1 setup | practice lower bound |

The first three findings carry an exact recovered feature reference. The pocket
has 5 recovered surfaces; the blind bore has 1. These are Transmog's own
`face`/`patch`/`role`/`kind` handles, carried into the cached report and the
Mu marker overlay for interactive selection.

## Showcase

- Live notebook: `https://jupyter.fpl.dev/lab/tree/workbench/EngineeringLab.ipynb`
- The notebook displays the real findings table, a cached 3D field-colored mesh
  poster, and a DFM feature selector. Selecting a finding sets the selected
  marker on the existing Mu 3D engine; no second renderer or scientific Python
  implementation is used.
- The same live notebook executes the `packages/transmog` contract through the
  existing wasmtime/Soil runner and displays its `true` result. This is actual
  Soil execution, not a Python DFM calculation.
- A cold reopen shows the cached PNG poster; the interactive widget is available
  when the kernel/widget manager is running.

## Coverage and explicit gaps

Covered by this slice:

- actual Transmog geometry and exact B-rep properties;
- actual core DFM rules plus drilling/milling/access process passes;
- severity, rule family, measured value, limit, basis and assumption;
- recovered feature/face references and surface geometry;
- real ray wall-thickness field;
- one coherent versioned Tend package and generic Mu mesh/marker presentation.

Not covered / not claimed:

- no FEA solve, no CFD/thermal solve, no CAM toolpath generation;
- no manufacturing release or inspection report;
- no Transmog WIT/Spore/provider interface was invented;
- Black Book remains audited as a Rust math source without an installed provider;
- no weapon design, manufacturing, targeting or terminal-effects workflow.

Follow-on gap tasks: `journals-transmog-cam-visualization`,
`journals-transmog-fea-benchmark`, `journals-transmog-heatsink-thermal-cfd`.

## Verification

- `packages/transmog` contract: **true** (`logs/transmog-contract.log`).
- Python/static Mu tests: **12 tests OK** (real scene, static fallback,
  degenerate triangle, zero-span bounds, constant scalar field, non-finite
  bounds/field/markers, declared-range coverage, widget marker selection).
- Chromium mesh/marker browser test: **1 test OK**, including a degenerate
  scene with zero-span bounds and a constant field; no page errors.
- Existing trajectory browser tests remain **3 tests OK**.
- Heavy Transmog build/export ran on `pris` in an Ubuntu 24.04 container with
  copied OCCT 7.9. Agora-One was used only for small artifact/presenter work;
  cleanup-worker headroom was verified at root ~57G free.

## VFS evidence

Root: `vfs://fpl/artifacts/journals-transmog-enclosure-1212/`.

| Evidence | VFS content id | SHA-256 |
|---|---|---|
| `notebook-live-poster.png` | `blake3:3c7153632de9ff263d8491a7d44eaa9b49ff7ebd3a526b686778519275bb6923` | `30909483d508c40c28e2d641bb1bdbb214e7a5c61c2a851d8f933027776a941f` |
| `engineering-mesh-browser.png` | `blake3:3b08e48118389fe3372d5faa499460734cbb13f871efe1d9bebd11a638debcd4` | `ce2b01ac4e9790915df78e79c123d622d187e0e3eebddf078a632bbb0dfcd314` |
| `executed-EngineeringLab.ipynb` | `blake3:90e0d9488e6ddb2202b326b9ac8c42fa87b84616974dc94aff6959be3a14358c` | `3c79ce655163e85c4e3f939d527751591a2f554a43af07981a008dd2c924d4e0` |

The manifest and attachments content ids are recorded in Marbles. Images were
captured from the actual running Jupyter notebook and the actual Chromium mesh
engine; no mock or non-running renderer image is used.
