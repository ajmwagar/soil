# Self-hosting the Soil compiler

Status: **bootstrap stages 0–4 complete; fixed point verified** (v0.0.2 source).

The compiler lives in `compiler/core.soil` and has two backends:

- `compiler/compile-wat` emits WebAssembly text
- `compiler/compile-wasm` emits the binary module, matching the Rust reference
  on the differential corpus and reaching a self-compilation fixed point

```lisp
(compiler/compile-source "(defun add (a b) (+ a b))")
```

```wat
(module
  (func $add (export "add") (param $a i64) (param $b i64) (result i64)
    local.get $a
    local.get $b
    i64.add
  )
)
```

## Why start with WAT

WAT lets us prove the compiler pipeline without owning Wasm binary section
encoding, LEB128, opcode tables, and the object representation. It is still a
compiler written in Soil, and its output runs under Wasmtime.

## Bootstrap stages

### Stage 0 — WAT compiler in Soil — done

- read forms with `(read source)`
- lower `defun`, `if`, arithmetic, comparisons, and calls
- emit text
- differential-test against the Rust compiler's shapes and semantics

### Stage 1 — binary emitter in Soil — done

`compiler/compile-wasm` emits LEB128 signed/unsigned integers, type/function/
export/code sections, and the same instruction stream as the Rust reference
compiler. The `soil-rust` differential tests compare the Soil compiler's bytes
with `soil_lang::compile` across the corpus.

### Wasm-hosted compiler — done

The compiler can run inside the `wasm32-wasip2` interpreter:

```sh
wasmtime run --dir . soil-compiler-wasm.wasm input.soil > output.wasm
```

The compiler logic is Soil. The first interpreter is the Rust-written
`soil-lang` core compiled to Wasm; that seed is what runs the first Soil-written
compiler.

### Stage 2 — object model — done

`compiler/runtime.soil` implements the Soil-native object runtime used by the
compiled compiler: linear memory, a heap, kind-tagged cons cells, strings,
symbols, byte buffers, environments, boxed integers, checked allocation, and
growing byte buffers. See [Object model](object-model.md).

### Stage 3 — compile the compiler — done

`scripts/selfhost-stage3-receipt.sh` runs the bootstrapped compiler to compile
`compiler/runtime.soil` + `compiler/core.soil`, validates the emitted Wasm, and
checks that the result executes. The meta-level reader, evaluator, and macro
expander are implemented in the compiled program rather than borrowed from the
host.

### Stage 4 — fixed point — done

`scripts/selfhost-stage4-receipt.sh` asks the stage-3 compiler to compile the
same source and compares the emitted bytes:

```text
stage3 == stage4
```

For the v0.0.2 release source:

```text
stage3_sha256 = aa1f2b5b6604514874f3c55da8aade3bb639b50eb17739ccabcc014a705774a6
stage4_sha256 = aa1f2b5b6604514874f3c55da8aade3bb639b50eb17739ccabcc014a705774a6
status        = fixed-point
```

The released `soil-compiler-v0.0.2.wasm` is this fixed-point module.

## Lowering status

WIT emission and canonical-ABI lowering are implemented in the same compiler:
interface exports, records, lists, options, results, variants, strings,
resources, query contracts, and component composition through Loam. Tend build
lowers a Spore source set to a core module before host componentization.

## Guardrail

The Wasmtime **runtime** stays in Rust. Self-hosting applies to the compiler:
Soil source → Wasm artifact. It does not mean writing a Wasm VM in Soil.

## Remaining boundary

- The Rust seed/bootstrap driver (`soil-c`, `soil-run`) remains in
  `ajmwagar/soil-rust`; `soil-c --selfhost` runs the Soil compiler from this
  repository.
- Releases are checksummed source/compiler artifacts, not signed native
  binaries or an OTA channel.
