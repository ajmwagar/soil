# engineering-native

A bounded native-sidecar plugin for Journals engineering work. It exports
`fpl:engineering/native@0.1.0` through the canonical Loam plugin model:

```text
consumer -> fpl:engineering/native -> Wasm adapter -> loam:plugin/ipc -> sidecar
                                                               |
                                                               +-> Transmog / black_book
```

The adapter contains no engineering math. The sidecar calls the actual owner
crates at their pinned revisions.

## Exposed methods

| Method | Actual owner calls | Notes |
|---|---|---|
| `geometry` | `transmog_kernel::assembly::assemble`, `Solid::geometric_properties`, `transmog_pipeline::rollback::recognize`, `transmog_dfm::analyse_process_with_view`, `transmog_dfm::wall::analyse`, `black_book::materials` | One-body DesignDocument only; returns `transmog.engineering.geometry.v1` and `soil.mesh3d.scene.v1`. |
| `stackup` | `transmog_dfm::mating::{MatingFit, stackup}` and `transmog_draft::iso::ToleranceClass` | ISO 2768-1 linear tolerances; no invented tolerance table. |
| `forward-kinematics` | `black_book::kinematics::forward_kinematics` | Planar two-link model; mm in, mm out; SE(3) math in metres. |
| `inverse-kinematics` | `black_book::ik::{solve_ik, solution_pose}` | Damped least squares; returns convergence and pose residual. |

## Build and qualify

```sh
./spores/engineering-native/build.sh
./spores/engineering-native/test.sh
```

`build.sh` uses the local Transmog source export at
`${TRANS_MOG_ROOT:-/home/ajmwagar/tm-build-oXxDH8}` and the pinned
`black_book` revision in that workspace's `Cargo.toml`
`f5a7c0b34635a48f29b70adad205995ca0f54dd2`. It creates a local OCCT prefix
symlink (`/home/ajmwagar/work/occt-prefix`) rather than modifying the system.
It packs `spore.lock` but does not install into the user's global Spore roots.

Install into isolated qualification roots:

```sh
ROOT="$PWD/.scratch/engineering-provider"
loam install ./spores/engineering-native --root "$ROOT/spores" --allow-unsigned-dev
loam install ./spores/engineering-native/consumer --root "$ROOT/commands" \
  --provider-root "$ROOT/spores" --allow-unsigned-dev
loam run --root "$ROOT/commands" --root "$ROOT/spores" engineering stackup \
  '{"outer_d_mm":10.770,"inner_d_mm":10.160,"pitch_mm":82.55,"tolerance_class":"m"}'
```

## Boundary

Civil engineering only. No weapon, targeting, terminal-effects or weapon-
manufacturing workflow is exposed. This plugin does not add FEA, CFD, CAM
toolpath, a second CAD kernel, a second DFM engine or a second robotics engine.
The local development seal is not a publisher trust decision.
