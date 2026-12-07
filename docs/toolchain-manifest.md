# Toolchain manifest

`toolchain.soil` is the canonical native S-expression pin table for a Soil
release. It records only artifacts this repository actually produces
(compiler/core/Tend) and describes Loam, LSP, and DevEx as external or
source-only seams. It is not a package manager and does not download or build.

## Selection

The existing install layout remains authoritative:

```text
~/.local/share/soil/versions/<version>/
~/.local/share/soil/current -> versions/<version>
```

`scripts/toolchain.sh` provides a minimal atomic selector over that layout:

```sh
scripts/toolchain.sh status
scripts/toolchain.sh select be64582
scripts/toolchain.sh rollback
```

`select` writes a temporary symlink and renames it over `current`; `rollback`
uses `current.previous`. No new registry, daemon, downloader, or package manager
is introduced.

## Release pins

For v0.0.1 the compiler is the fixed-point Wasm module
`a207f99775e0217a0ad9a18c74432b6fae2fdd60a18d3f57a6dcde615dba3d1b`.
Core and Tend are source packages with the digests in `toolchain.soil` and the
release `SHA256SUMS`. Runtime/LSP/DevEx versions are intentionally not invented.
