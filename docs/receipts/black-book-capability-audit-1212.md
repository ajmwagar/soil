# black_book capability audit (before further numerics)

Date: 2026-12-12  
Lane: `journals-scientific-showcase-1212`  
Scope: inspect the actual `black_book` source, installed Spore set, WIT/IPC
exports and tests before adding any further numerical or robotics code.

## Source inspected

- Local cargo checkout:
  `/home/ajmwagar/.cargo/git/checkouts/black_book-ce36f4b359462b6f/f5a7c0b`
- Revision: `f5a7c0b34635a48f29b70adad205995ca0f54dd2`
  (2026-10-23, `Merge pull request #1 from FuturePresentLabs/pi/dfm-pure-math`)
- Repository identity: `https://github.com/FuturePresentLabs/black_book`
- The local cargo database contains only this `master` revision. A direct
  `git ls-remote` to GitHub was refused for both SSH and HTTPS in this lane, so
  this audit pins `f5a7c0b`; it does **not** claim a newer remote revision.

The crate is a direct product-independent Rust library. `Cargo.toml` has
`std`/`alloc`/`libm` feature tiers, two binaries (`black-book-lint`,
`rocket-motor-evaluate`), and no `cdylib`/`wasm32`/plugin crate type.

## Installed Spore / WIT / IPC status

No `black_book` Spore or plugin is installed on this host:

- `~/.local/share/fungos/spores/*/spore.toml` contains no `black_book`
  identity or module.
- `~/.config/mycelium/mcp-spores.json` activates only `fpl.twenty`; it has no
  `black_book` provider.
- No installed `.wasm`, `spore.toml`, `plugin.toml`, or provider manifest under
  the fungOS/mycelium configuration roots mentions `black_book`.
- The `black_book` repository contains **no WIT files, no plugin manifest, and
  no IPC exports**. It is therefore not currently callable through a qualified
  Loam/Tend provider path from Soil.
- `transmog-ffi` links the Rust crate and exposes Transmog geometry/reconstruction
  functions, but its C ABI does not expose the `black_book` numerical modules.

This is a real gap, not an assumption: an installed Spore/WIT/IPC bridge must be
authored and qualified by the plugin owner before a Tend library can make real
provider calls. No speculative provider method names are recorded here.

## Actual Rust APIs and evidence

The crate's own `tests/calculation_inventory.rs` enumerates **56 calculation
modules** with source-reproduction, invariant and invalid-input evidence routes.
The repository has **31 integration test files** with **308 `#[test]` functions**
plus module unit tests. Relevant public API surfaces:

### Math, transforms, estimation
- `linalg`: fixed-size `Matrix<R,C>` and `Vector<N>`; arithmetic, transpose,
  symmetrize, Cholesky factorization, SPD solve/vector solve, `inverse_spd`.
  Only SPD/Cholesky operations are implemented — no generic LU/QR/general solver.
- `transform`: `Transform3`, compose, inverse, apply point/vector, SE(3)
  `exp`/`log`, adjoint.
- `attitude`: quaternions, axis-angle/rotation-vector conversions, rotation
  matrix, skew, attitude error-state model.
- `rigid_body`: mass properties, inertia about a point, rigid-body step,
  gravity, thrust axis.
- `estimation`: linear and error-state Kalman filters.
- `optimization`: QR least squares and Levenberg–Marquardt.
- `decomposition`: singular/eigen decomposition and reconstruction.
- `control`: PID and first-order low-pass filter.
- `trajectory`: trapezoidal and quintic motion profiles.

### Robotics / mechanisms
- `kinematics`: `RigidTransform`, fixed/revolute/prismatic `JointTree`,
  forward solution, gear-mesh coordinate coupling, `KinematicModel`,
  `forward_kinematics`, `space_jacobian`, `end_effector_twist`,
  `point_velocity`.
- `ik`: bounded damped least-squares `solve_ik`, optional joint limits,
  nullspace limit avoidance, `solution_pose`.
- `gears`, `roller_chain`, `steering`, `flywheel`-adjacent rigid-body modules.

### Civil aerospace / fluids / structures
- `naca_airfoil`: NACA 4-digit **geometry only** (mean line, thickness,
  upper/lower surfaces, outline). It explicitly does not estimate lift, drag,
  transition, stall, or structural capacity.
- `orbital`: two-body constants, specific energy/angular momentum,
  circular/escape velocity, period, vis-viva, Kepler solve, state-vector ↔
  elements, propagation, Hohmann transfer.
- `fluids`: incompressible pipe loss/restriction, ideal-gas restriction,
  choked relief area, thin/thick cylinder stress, leakage, face-seal screens.
- `structural_mechanics`: four Euler–Bernoulli beam cases, Euler columns,
  square-plate deflection, plane stress/von Mises, stress concentration,
  spoke-arm stress, natural frequency, shock spectrum, resonance screen.
- `materials`, `fatigue`, `safety_factor`, `pressure`, `thermal` and related
  cited data/limit modules.

### Tests actually run in this audit

- `cargo test --test calculation_inventory -- --nocapture` → **2 passed**,
  including the unique-evidence-route gate over all 56 modules.
- `cargo test --test numerical_verification --test structural_mechanics` →
  **5 + 5 passed** (rational Cholesky reference, SPD sweeps, Kalman golden run,
  beam/column/plate/stress/modal reproductions and rejection cases).
- Domain unit tests: `kinematics` **8 passed**, `ik` **7 passed**, `orbital`
  **9 passed**, `naca_airfoil` **8 passed**, `transform` **7 passed**,
  `rigid_body` **5 passed**.

Logs: `artifacts/journals-scientific-showcase-1212/logs/black-book-*.log`.

## What is genuinely missing (gap-fill only)

The current ChaosLab/WaveLab libraries do not duplicate the Rust modules above:

- `black_book` has no generic ODE integrator, no Lorenz-63 field, and no
  phase-portrait/sensitivity API. `lib/numerics.soil` owns only that bounded
  gap for ChaosLab.
- `black_book` has no wave interference/standing-wave scalar-field API.
  `lib/waves.soil` owns that bounded analytic gap for WaveLab.
- The Soil scalar `sqrt`/`sin`/`cos`/`log10` helpers exist because no provider
  call path is installed; they are not presented as a replacement for
  `black_book::linalg`.
- Robotics and aerospace notebooks must **not** implement forward/inverse
  kinematics, orbital propagation, NACA geometry, beam screens or fluid
  equations in Soil. Those should call the existing Rust APIs through a
  qualified provider when the bridge exists.
- `naca_airfoil` is geometry only. Any future civil aerospace pressure/lift
  visualization needs a separately qualified aerodynamic model; it must not be
  invented from the geometry API.

## Required next step

Create/qualify the missing `black_book` Loam IPC/plugin and typed Tend wrapper
with its owner before extending the scientific showcase into robotics or
aerospace numerics. The wrapper must pin a source revision, expose only the
actual functions above, return typed errors/units/provenance, and pass
provider-call, numerical-correctness and benchmark checks. Until then, no real
provider reuse is claimed.
