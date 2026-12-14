# Soil image architecture: generic source eval and typed import plans

Date: 2026-12-13  
Task: `soil-smyx`  
Base: `abdd3ee` (`feat/journals-transmog-provider-1213`)  
Soil: `016efce` (`feat/soil-smyx-canonical-image`)  
Loam: `a0855be` (stream transport), `d514c90` (generic source/plan/sidecars)

## Outcome

Loam native and managed Soil images now evaluate general Soil source without a
Loam-side interpreter:

```text
native:  loamd image eval
           -> LiveImage Store
           -> image module export loam:image/source@0.1.0
           -> canonical Soil core/image interpreter inside the image
           -> typed WIT provider imports / loam:plugin/ipc
           -> Transmog/black_book and SymEngine sidecars

managed: loamd image eval
           -> external command runtime
           -> loam run --stream soil-engineering
           -> canonical core/image.soil + tools/image/main.soil
           -> same typed provider imports
```

The evaluator is the image module or command. Loam does not parse or evaluate
Soil source and does not start a second evaluator.

## Runtime contract

New native source ABI: `wit/loam-image.wit` `loam:image/source@0.1.0`.

- `eval(session, source, limits) -> result<string,string>`
- `checkpoint(session) -> result<string,string>`
- `restore(session, checkpoint) -> result<string,string>`
- `attach(session) -> result<string,string>`

`eval` retains definitions and macros in one Store for the image lifetime.
Source errors are explicit and preserve prior definitions. `attach` reconnects
without replaying cells. `restore` is explicit, admin-authorized replay.

Eval and lifecycle/admin are separate ACL scopes:
`eval`, `checkpoint`, `restore`, `attach`, `inspect`, `call`, `patch`,
`activate`, `rollback`, `replace`. A principal with `eval` but not `checkpoint`
can evaluate cells and cannot checkpoint.

`loamd image eval --request-id ID` echoes the id on the response.

## Generic plan and ACL

`ImageHostPlan` now resolves:

- actual non-WASI imports from the image module component type;
- explicit `[image] imports` and optional `[image] tend_lock`;
- manifest `[deps]` exact provider version pins;
- manifest `[grants]`;
- manifest `[denied]`;
- execution context `image_imports` as a narrowing principal ACL;
- installed providers and provider sidecar/module/lock identity.

Refusals are typed:

```text
no-grant
principal-denied
manifest-denied
missing-provider
incompatible-version
ambiguous-provider
```

`image start` fails closed on any refusal. The plan is deterministic and sorted;
the resolved provider entries are carried into the native start, so it cannot
rescan roots and choose a different version.

The Tend audit found the current `tend.lock.v1` resolves source paths and package
digests, not typed WIT imports. The image plan now verifies the pinned Tend lock
and records its manifest digest and package pins; it does not invent WIT
requirements that the Tend graph does not declare.

## Two native providers in one image

The real fixture `tests/fixtures/engineering-image-native` imports both:

- `fpl:engineering/native@0.1.0` -> `fpl.engineering.native@0.1.0`
  (actual Transmog geometry/DFM/stack-up and black_book FK/IK)
- `fpl:symbolic/math@0.1.0` -> `fpl.symbolic.symengine@0.1.0`
  (actual SymEngine sidecar)

Loam routes `loam:plugin/ipc` methods by the provider's exported function names.
An image with two native-sidecar providers no longer sends every method to the
first sidecar. The command runner uses the same routing.

## Tests

```sh
LOAM_BIN=/home/ajmwagar/loam-live-activation/target/release/loam \
LOAMD_BIN=/home/ajmwagar/loam-live-activation/target/release/loamd \
  python3 scripts/test-image-runtime-contract.py

LOAM_BIN=/home/ajmwagar/loam-live-activation/target/release/loam \
LOAMD_BIN=/home/ajmwagar/loam-live-activation/target/release/loamd \
  scripts/test-soil-provider-image.sh
```

Actual results:

```text
native image contract ok: source eval, macros, Transmog+Black Book and SymEngine, ACL, errors, Tend, checkpoint, principals
soil provider image ok: persistent state, geometry/DFM, FK/IK, articulation, symbolic, explicit error
soil provider image regression ok
```

`cargo test -p loam --lib` passes: 274 passed, 2 ignored.

Trace: `artifacts/journals-soil-image-contract-1213/image-contract-trace.log`.

## Exact blockers and boundaries

1. Loam `d514c90` is a local commit. It is not pushed or released, and the
   installed `/usr/local/bin/loam` and `/home/ajmwagar/.local/bin/loamd` were
   not replaced. All tests used the isolated release binaries from
   `/home/ajmwagar/loam-live-activation/target/release/`.
2. The image module must export `loam:image/source@0.1.0` (or be a managed
   command image). Existing compiled images that export only `probe` keep the
   bounded lifecycle vocabulary.
3. The current Tend lock has no typed WIT imports. The plan verifies and records
   Tend pins, but it does not derive WIT imports from Tend source. If Tend gains
   WIT requirements, a mapping owner is required.
4. The command runner still has no filesystem preopen. Managed image source
   therefore cannot `fs/read` host files; test RON was inline. This is separate
   from source evaluation and remains an owner change.
5. Source timeout is the Loam Store epoch deadline (5 s) per eval call. The
   `timeout-ms` field in the source limits is passed to the image but the image
   fixture currently does not use it for a second deadline.
6. Checkpoint is an explicit source replay performed by the image module. It is
   never used by `attach`/reconnect, so reattach has no side-effect replay.
   A future image may use a different state snapshot shape; the host only
   transports it.
7. No production ACL was changed. Tests use isolated contexts under a temporary
   contexts dir and an isolated `loamd` socket. No broad restart or managed
   image overwrite was performed.

## Integration boundary

This is core-runtime canary evidence, not Journals production acceptance.
Soil-only Journals integration waits on the Loam release/native director and a
versioned image package built against the released source ABI.
