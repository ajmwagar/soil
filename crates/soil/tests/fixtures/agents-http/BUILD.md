# agents-http fixture

This guest is checked in as `../agents-http.wasm` so the host test does not
need a network or a guest toolchain. It imports `soil:agents/observe@0.2.0` and
exports `wasi:http/incoming-handler`.

Source: `crates/soil/tests/fixtures/agents-http` (a nested, non-workspace
package). Built with:

```sh
cargo build --target wasm32-wasip2 --release
```

The checked-in binary was rebuilt for the canonical parent-bearing 0.2 contract
with Rust 1.98.1. It was originally built by the fleet builder. The
`wasi:cli@0.2.9` imports are the Rust WASI target's imports; the other WASI
interfaces are `0.2.12` from `wit/deps`. The test only consumes the committed
binary, so a clean checkout does not build the fixture.
