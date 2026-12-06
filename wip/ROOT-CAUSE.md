# Recovered macro-registry invalid-Wasm root cause

Failing WIP: `wip/macroexpand-repro.soil` (commit 6bef98c9).

## Exact failure

```
func 120 failed to validate
type mismatch: expected i64 but nothing on stack (at offset 0x1f26)
```

At binary offset `0x1f26` the opcode is `call 39`, not the function end:

```
@1f20 i64.const 1
@1f22 local.get 0
@1f24 call 53          ; rt/nth
@1f26 call 39          ; rt/string-copy
```

`39` is `rt/string-copy`, type `(param i64 i64 i64 i64 i64 i64) (result i64)`.
The source passed one operand (`rt/nth` result). The compiler emitted the call
without checking arity, so only `wasm-tools validate` caught it.

## Fix

`rt/macro-register` must use `rt/text-copy` for a one-argument text copy, or
pass all six `rt/string-copy` operands. The compiler fix on `fix/call-arity`
also rejects fixed-arity calls before emitting invalid Wasm.

## Artifacts

- `wip/repro-120.wasm`: exact invalid binary.
- `wip/repro-120.stack.wat`: `wasm-tools print --print-offsets --print-operand-stack` output.

Do not merge this WIP branch.
