# Object model for compiled Soil

Status: **disjoint handle band, boxed integers, and kind-tagged objects**, 2026-12-06.

Soil owns the object model. Loam is the Rust/Wasm engine: it instantiates
modules, provides memory limits and host capabilities, and runs the code. Loam
does not own strings, cons cells, or the allocator.

## Decision

Linear memory plus i64 values, written in Soil and compiled by the Soil compiler.

```text
value = i64
  ordinary integer  immediate; any bit pattern outside the handle band
  object handle     handle-base() + low-32-bit heap pointer
  boxed integer     kind=4 object; used when an integer bit pattern is in the band
```

The handle band is `[2^40, 2^40 + 2^32)`. Objects carry a magic+kind header;
`rt/tag?` accepts a handle only when the pointer is aligned, inside the allocated
heap, and the header exactly matches. `rt/int` boxes a numeric value whose bit
pattern falls in the band, so a large integer is never mistaken for a cons or
text object. Negative integers and ordinary small integers are always immediate.
The band is a value tag, not a memory address.

Object layout, with a kind word so a handle can be inspected instead of assumed:

```text
cons      +0 kind=0, +8 car,  +16 cdr          (24 bytes)
string    +0 kind=1, +8 length, +16 element 0  (16 + 8n)
symbol    +0 kind=2, +8 length, +16 element 0  (16 + 8n)
```

One i64 per character keeps the binary emitter free of byte loads. A character
is its code, so string and symbol comparison is the same loop (`rt/text-equal?`),
and a symbol compares equal to the string that spells it — lookup does not
require interning to be correct.

## Environment

An environment is an association list of `(name . value)` pairs:

```lisp
(rt/env-new)
(rt/env-bind env name value)
(rt/env-lookup env name)
```

`env-bind` prepends, so the newest binding shadows older ones, which is the
semantics a lexical environment needs.

## Provenance

`compiler/runtime.soil` is the runtime. `tests/selfhost-objects.soil` holds only
probes, and `scripts/test-selfhost-objects.sh` concatenates the two before
compiling, so the tested runtime is the shipped one.

The gate runs with no Rust in the loop:

```text
soil-run.sh (bootstrapped soil-wasm.wasm) -> bytes-to-wasm.py -> wasmtime
```

```sh
scripts/test-selfhost-objects.sh
# ok rt/test-env-lookup = 42
# ok rt/test-env-shadow = 43
# selfhost-objects: ok
```

## Still ahead

- Byte-accurate *text*: one i64 per character is fine for names; `rt/bytes-*`
  buffers are byte-accurate and the binary emitter now has
  `i32.load8_u`/`i32.store8`/`i32.add`. Moving text onto bytes is the next step.
- Symbols as a distinct type in the reader (today a literal is a string).
- Hash tables for large environments; the assoc list is O(n).
