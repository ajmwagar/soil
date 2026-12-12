# Transmog engineering workbench — first bounded CAD/DFM integration

Date: 2026-12-12
Task: `journals-transmog-engineering-workbench` (parent `journals-scientific-showcase`)
Lane: Journals engineering
Branch: `feat/journals-transmog-engineering-1212`
Base: `e959f68` (`journals-chaoslab-3d-webgpu-1212`, which includes the persistent Mu and typed 3D scene work)

## Delivered

1. **Actual Transmog bracket geometry.** Two authored `DesignDocument` variants
   (`bracket-6.ron`, `bracket-8.ron`) build a single benign Al 6061 mounting
   bracket: an 80 × 50 × 8 mm base and an 8 × 50 × 52 mm upright, four base
   clearance holes and two upright clearance holes. The only difference is the
   clearance diameter (6 mm vs 8 mm).
2. **Actual mass/geometric properties** from the existing Transmog kernel:
   exact B-rep volume (`ExactBrep`), centroid, volume inertia, bounding box and
   surface area. Mass is `rho * V` at 2700 kg/m³ from
   `black_book::materials::density_kg_per_m3`.
3. **Actual DFM report** from `transmog-dfm` over its existing recovery/view
   path, Taig tooling profile and MTK 2026.6.0 compatibility process defaults.
4. **Actual wall field** from `transmog-dfm::wall::analyse` (ray method, both
   directions, nearest exit), sampled per triangle and averaged to mesh vertices.
5. **Reusable Soil wrapper** `lib/engineering.soil` and contract test
   `lib/tests/engineering.soil`; wrapper output is available to Tend/Journal
   callers without reimplementing any CAD/DFM code.
6. **Typed generic mesh/field scene** `soil.mesh3d.scene.v1`, implemented by
   extending the existing `mu_trajectory3d` 3D engine with a mesh pipeline and
   the same camera/orbit/pan/zoom/WebGL2/Canvas2D fallbacks. No second renderer
   engine and no Python scientific calculation were introduced.
7. **Live notebook** `workbench/EngineeringLab.ipynb`, with cached PNG poster
   for cold reopen and a dropdown that switches between the two cached variants.
   URL: `https://jupyter.fpl.dev/lab/tree/workbench/EngineeringLab.ipynb`
8. **Real browser evidence** from the mesh engine and the live Jupyter notebook.

## Measured results

| Variant | Volume mm³ | Mass g | Fidelity | DFM | Blockers | Wall field mm | Triangles |
|---|---:|---:|---|---|---:|---|---:|
| d6 | 51442.832 | 138.90 | ExactBrep | makeable | 0 | 6.665–14.017 | 2352 |
| d8 | 50387.257 | 136.05 | ExactBrep | makeable | 0 | 6.804–14.162 | 2352 |

The single DFM finding on each variant is `setup-count` (Note): two setups from
four access directions, with the profile explicitly saying the grouping is a
lower bound. No blocker or warning was reported. The DFM process limits are
practice/compatibility defaults, not published standards.

Independent numerical check: both volumes match the closed-form
two-prism-minus-through-holes formula to `< 1e-6 mm³` in
`lib/tests/engineering.soil`. This validates the measured B-rep volume; it does
not validate a structural or thermal solution.

## Commands and receipts

- Transmog build (on `pris`, Ubuntu 24.04 container, copied OCCT 7.9 runtime):
  `cargo build --release -p transmog-engineering-export`
- Export:
  `bracket-export bracket-6.ron <out>/6 bracket-dia-6`
  and the same for 8 mm.
- Soil contract:
  `wasmtime run ... lib/numerics.soil lib/engineering.soil lib/tests/engineering.soil tests/engineering-contract.soil`
  → `true` (`logs/engineering-soil-contract.log`).
- Python contract/static tests: **9 tests OK** (`logs/python-contract-tests.log`).
- Chromium mesh engine test: **1 test OK** (`logs/browser-mesh-test.log`),
  screenshot `engineering-mesh-browser.png`.
- Live Jupyter notebook screenshot: `notebook-live-poster.png`.

## Capability gaps, stated rather than filled

- **No FEA solver installed or invoked.** No stress, deflection, modal or
  fatigue result is claimed. The next bounded step is a cantilever/coupon
  benchmark against a closed-form solution only when a real solver is available.
- **No CFD/thermal solver installed or invoked.** No heat-sink result is claimed.
- **No CAM toolpath generated.** Transmog has CAM types but this slice does not
  claim a toolpath visualization or postprocessor.
- **Black Book provider gap remains.** The Rust crate has useful math, but no
  installed Black Book Spore/WIT/IPC provider; this slice does not invent one.
- The wall field is measured on the tessellated closed boundary; it is a DFM
  geometric field, not a solver field.
- DFM setup grouping and process limits are profile/practice data, not standards.
- No weapon design, weapon manufacturing, targeting or terminal-effects workflow
  exists in this slice.

## Provenance boundary

The Transmog source used for the export was the current local canonical snapshot
`tm-build-oXxDH8`; its pinned `black_book` revision `f5a7c0b` was used for the
build. The export harness is a one-off build-host tool, not a new Transmog
product surface. The checked-in artifacts are the actual output files produced
by that run; `scene-cache.json` only selects between cached variants.

## VFS evidence

The evidence tree is `vfs://fpl/artifacts/journals-transmog-engineering-1212/`.
Manifest and attachment CIDs are recorded in Marbles; the images below are
content-addressed and independently retrievable.

| Evidence | VFS content id | SHA-256 |
|---|---|---|
| `notebook-live-poster.png` (live Jupyter mesh poster) | `blake3:6f1a285f4b78f734b1d32a1449c6be2e6ba2d972ca411aa315e40748d908d7ff` | `f03c98b116e26f59f74275267ed48ef7a7acf9806792a1c56133b851b082e294` |
| `notebook-live.png` (live Jupyter top) | `blake3:a1c1696567d3968706dcef4ea18ac77a3f0e7b9c39e8347ed5681017b753434c` | `5b17dcb103433f3f7b9011141188e194bf5821611dd7be2fbe9788c94027740a` |
| `engineering-mesh-browser.png` (actual mesh engine) | `blake3:dd85de7148406fc04a108780aabd9df6f77c63c6943da17bc9cdd730bcb81333` | `d71bafa7f5030e311f08d8acd4b611ea53a0387d86c4981f92031f0e3bf4b521` |

The executed notebook and the actual geometry/DFM/scene files are in the same
VFS prefix. No image was generated from a mock or from a non-running renderer.
