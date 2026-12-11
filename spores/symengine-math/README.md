# SymEngine symbolic math (contract retained; implementation deferred)

The typed `fpl:symbolic/math@0.1.0` contract in `wit/symbolic.wit` is kept in
canonical soil because the Journals symbolic kernel test validates it.

The Rust adapter/consumer, Cargo workspaces and C++ SymEngine sidecar are
**deferred**: canonical soil forbids tracked Rust/Cargo implementation
(`scripts/check-no-rust.sh`). The exact deferred spore is preserved in
`artifacts/tend-release-integration-1211/symengine-math-deferred-1211.patch`
(sha256 `8fef4042b744b1f92c8165ff446c6d09dd2267094b5536e788406a8e13bd345e`)
and must land through a separately reviewed change or in a runtime/spore
repository, not by weakening the no-rust gate.
