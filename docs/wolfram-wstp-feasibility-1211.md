# Wolfram WSTP adapter feasibility — bounded note

Status: **feasibility only; no action taken.** No license was accepted, no
Wolfram account was created, nothing was downloaded, and no paid activation was
started.

WSTP is Wolfram's proprietary native protocol/library. A real adapter would need
a Wolfram Engine/Mathematica installation and its `libWSTP` headers and runtime,
then would fit the same shape as this prototype: a native sidecar behind a Wasm
adapter and `loam:plugin/ipc`. That is technically plausible, but it is **not**
a permissively licensed dependency and cannot be vendored like SymEngine.

Commercial use, redistribution, CI/fleet use, version pinning and support all
depend on the applicable Wolfram license terms. The free Engine offer is an
account/download/activation flow with its own use restrictions; this task
explicitly forbids exercising it. Therefore the plugin remains SymEngine-only
for now and any WSTP work requires an owner/legal decision and an actual license
grant before code or download.
