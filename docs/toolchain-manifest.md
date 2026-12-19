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
scripts/toolchain.sh select <version>
scripts/toolchain.sh rollback
```

`select` writes a temporary symlink and renames it over `current`; `rollback`
uses `current.previous`. No new registry, daemon, downloader, or package manager
is introduced.

## Release pins

For v0.0.2 the compiler is the fixed-point Wasm module
`aa1f2b5b6604514874f3c55da8aade3bb639b50eb17739ccabcc014a705774a6`,
emitted by the stage-3/stage-4 fixed point at commit
`48015bca7af373f4a02026ff864f3404b36ee012`. Core and Tend are source packages
with the digests in `toolchain.soil` and the release `SHA256SUMS`
(`3e50130630e95563b8a40968e5be17dae08db0b1058c89ffd84fdba3859ae6c2`,
`e937536d1412923cecbe83b6b029df0cc64ea68f8a1ede87e919122a5467d1bf`,
`35f411dda8c4ea433974b36b3d183dda60dd7c6897b859f6d50145e48a314a00` for the
compiler/core/tend archives). Runtime/LSP/DevEx versions are intentionally not
invented.
