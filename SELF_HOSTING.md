# Self-hosting status

What is self-hosted here is the **compiler**, not the machine. Soil source is
read, lowered and emitted to a Wasm module by a compiler written in Soil. The
Wasm VM underneath stays Rust — that is deliberate and not part of this gap.

```text
compiler/core.soil     reader → lowering → WAT → Wasm binary, WIT emitter, canonical ABI
compiler/runtime.soil  the object runtime the compiled program links against
compiler/*-main.soil   entry points (component WAT, WIT, binary)
```

The canonical repository contains **no Rust**. Everything measured below was run
on the bootstrapped runtime (`~/.local/share/soil/current/bin/soil-wasm.wasm`),
not on the native interpreter:

```sh
scripts/soil-run.sh core/prelude.soil "$SOURCE" compiler/core.soil compiler/main.soil
```

## Stage table

| stage | what it means | status | evidence |
| --- | --- | --- | --- |
| 0 | WAT compiler written in Soil | **done** | `compiler/compile-wat` |
| 1 | binary emitter in Soil, byte-matches the Rust reference on the corpus | **done** | `soil-rust` differential tests |
| 2 | object model the compiler needs to represent itself | **done** | `compiler/runtime.soil`; text/bytes/symbols/env/primitive floor |
| 3 | compile the compiler, run the result, compare on the corpus | **done** | `scripts/selfhost-stage3-receipt.sh` returns `status: ok` |
| 4 | fixed point: `stage3 == stage4`, then re-bootstrap | **done** | `scripts/selfhost-stage4-receipt.sh` returns `status: fixed-point` |

For the current v0.0.2 release source, stage 3 and stage 4 are byte-identical:

```text
stage3_sha256 = aa1f2b5b6604514874f3c55da8aade3bb639b50eb17739ccabcc014a705774a6
stage4_sha256 = aa1f2b5b6604514874f3c55da8aade3bb639b50eb17739ccabcc014a705774a6
status        = fixed-point
```

The receipt also records the pinned bootstrapped `soil-wasm.wasm` digest and the
`runtime.soil` / `core.soil` source digests, so a fixed-point result is
reproducible from the released sources and seed.

## What works today

Toolchain, all on the bootstrapped runtime:

- reader, macro expansion, evaluation, and lowering are implemented inside the
  compiled compiler — stage 3 validates and executes, and stage 4 converges on
  the same bytes
- WIT emission and canonical-ABI lowering for imports and exports: records,
  lists, options, results, variants, strings, resources, and query contracts
- component composition through Loam, Tend build lowering a Spore to a core
  module, and 0.2 WIT language contracts
- object runtime: kind-tagged values, text/bytes/symbols/environments, checked
  allocation, growing byte buffers, and proper tail calls
- `scripts/test-selfhost-objects.sh` compiles `compiler/runtime.soil` together
  with its object probes and runs them under Wasmtime

The object model is kind-tagged and value-disjoint:

```text
ordinary integer  any i64 outside the handle band, immediate
object handle     handle-base() + low-32-bit pointer, header has magic+kind
boxed integer     kind=4; required for numeric bit patterns inside the band
cons      +0 kind=0, +8 car,  +16 cdr          (24 bytes)
string    +0 kind=1, +8 length, +16 element 0  (16 + 8n, one i64 per char)
symbol    +0 kind=2, +8 length, +16 element 0
bytes     +0 kind=3, +8 length, +16 capacity, +24 data (u8)
env       assoc list of (name . value); env-bind prepends, so shadowing works
```

A handle is only accepted when its pointer is aligned, inside the allocated
heap, and its header exactly matches the magic+kind word. The probes cover the
band boundaries, negative integers, boxed-number round trips, and the text/
bytes/symbol predicates.

## Verify the fixed point

```sh
scripts/selfhost-stage3-receipt.sh   # stage 3 compiles the compiler; validates
scripts/selfhost-stage4-receipt.sh   # stage 4 compiles the same source; compares bytes
# status: fixed-point
```

The released compiler tarball contains `soil-compiler-v0.0.2.wasm`, the emitted
fixed-point module, plus its `stage4-receipt.json`.

## What remains outside this milestone

- The Wasm VM and the first bootstrap seed remain Rust (`ajmwagar/soil-rust` and
  Wasmtime/Loam). A self-hosting compiler still needs something to run the first
  Wasm module.
- Releases are checksummed source/compiler artifacts, not signed native
  installers or an OTA channel.
- `soil-c` is the Rust bootstrap driver in `ajmwagar/soil-rust`; `--selfhost`
  runs the Soil compiler from this repository. It is not a second compiler
  implementation in this repository.

## Non-goals

- Replacing Wasmtime with a Soil VM.
- Bootstrapping without a Rust first stage: something has to run the first
  `soil-wasm.wasm`.

## See also

- [docs/self-hosting.md](docs/self-hosting.md) — stage history and the
  differential-test rationale
- [docs/object-model.md](docs/object-model.md) — object layout and env semantics
- [docs/toolchain-manifest.md](docs/toolchain-manifest.md) — release pins
- [docs/mutation-and-fuzzing.md](docs/mutation-and-fuzzing.md) — the testing
  work that comes after the compiler stops moving daily
