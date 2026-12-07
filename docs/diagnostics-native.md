# Native Soil diagnostics

Status: minimum native diagnostic/debugger value vertical; no JSON-first schema.

## Native representation

A diagnostic, condition, source span, frame, trace and debugger snapshot are
ordinary Soil records (assoc lists). They are read with `field`, printed with
`diag/human`, and serialized only at an external boundary:

```soil
(diag/make
  (list
    (list :code "compiler.missing-symbol")
    (list :phase "stage3/target-link")
    (list :severity "error")
    (list :message "target function is missing")
    (list :span (diag/span "compiler/core.soil" 120 138))
    (list :form "(macroexpand form)")
    (list :symbol "macroexpand")
    (list :expected "callable")
    (list :actual "unbound")
    (list :operands (list 1 2 3))
    (list :frames (list (diag/frame
                          (diag/frame-handle "session" 7 0 "wasm/expand-tree")
                          "compiler/core.soil" (diag/span "compiler/core.soil" 120 138)
                          "call macroexpand" 118 8484)))
    (list :digests (list (list :kind "runtime" :sha256 "…")))
    (list :reproduction "scripts/selfhost-stage3-receipt.sh")
    (list :cause "macroexpand not defined in target module")))
```

`diag/field` is the native accessor. `diag/to-json` and `diag/from-json` are
external interoperability adapters over the same record; they do not define a
second truth. LSP/DAP/WIT adapters project the same value.

## Required fields and honesty

- versioned `:schema` (`soil.diagnostic.v1`);
- stable `:code`, `:phase`, `:severity`, `:message`;
- `:span` with `:state "known"` or explicit `:state "unknown"` plus reason;
- `:form`, `:symbol`, `:expected`, `:actual`;
- bounded, redacted `:operands`;
- macro `:expansion_chain`;
- `:frames` with session/generation-scoped `:handle`, no raw pointers;
- source/artifact `:digests`;
- `:reproduction` and `:cause`.

Unknown metadata is represented as an explicit unknown record; it is never
invented. Frame handles are logical identities, not persisted raw pointers.

## Debugger surface

The minimum is inspect-only: structured backtrace, source/IR inspection, and
opt-in bounded traces of calls, macro expansion, and type/stack effects. The
REPL exposes the native diagnostic value and context. Breakpoints, step/continue,
locals/frame inspection, and safe restart remain next steps; no full debugger is
claimed.

## Current compiler integration gap

The pure-Soil reader currently retains forms but not source spans. The compiler
emitter does not yet emit a Wasm name/source map. The diagnostic vertical above
is native and tested, but exact source-mapped compiler errors and
function-index→IR mapping require those two producer hooks. This is reported as
an explicit prerequisite, not fabricated metadata.
