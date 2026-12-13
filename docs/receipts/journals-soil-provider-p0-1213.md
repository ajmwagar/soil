# P0 correction: Soil-only provider execution audit and blocker

> Resolution (2026-12-13): the stdin transport blocker in this receipt is fixed
> by `loam run --stream` and the canonical `core/image` external runtime path.
> See `docs/receipts/journals-soil-provider-image-1213.md`. The notebook rejection
> and the no-Python-fallback boundary below still stand.

Date: 2026-12-13  
Branch: `feat/journals-transmog-provider-1213`

## Founder rejection audit

The following notebooks are **rejected as delivered**:

| Notebook | Kernel | Exact problem |
|---|---|---|
| `EngineeringLab.ipynb` | `python3` | Python cells read cached JSON and import Python renderer modules. |
| `EngineeringLabLive.ipynb` | `python3` | Python cells call `loam` via `subprocess`; Python builds requests and parses provider results. |
| `RoboticsLab.ipynb` | `python3` | Same Python subprocess orchestration; `articulation` was Python-driven. |
| `EngineeringProviderLab.ipynb` | `python3` | Same Python provider orchestration. |

None of these is a Soil notebook. They are retained only as historical evidence;
they are not accepted as the corrected implementation.

## Real Soil + native provider bridge (built)

`spores/engineering-soil` is a new canonical bridge:

```text
Soil source
  -> embedded Soil interpreter
  -> fpl:engineering/native@0.1.0 WIT import
  -> Loam plugin adapter
  -> loam:plugin/ipc@0.1.0
  -> native sidecar
  -> actual Transmog / black_book Rust owners
```

- `spores/engineering-soil/wit/engineering.wit` — the actual typed interface
  imported by the Soil interpreter.
- `spores/engineering-soil/src/main.rs` — soil-wasm Host mapping of
  `host-call` to the typed WIT provider; no scientific math.
- `spores/engineering-soil/lib/engineering.soil` — versioned Soil bindings:
  `geometry`, `stackup`, `fk`, `ik`, `articulation`.
- `spores/engineering-soil/command.toml` requires
  `fpl:engineering/native@0.1.0`.
- `scripts/soil-image-engineering.py` — transport adapter for a persistent
  image, explicitly transport-only.

The command composes and runs under Loam. This is actual Soil execution, not
Python:

```text
$ loam run --root .scratch/engineering-provider/commands \
    --root .scratch/engineering-provider/spores soil-engineering \
    < soil-engineering-eval.jsonl

{"ok":true,"result":{"existing":false,"image":"s1","session":"s1"}}
{"ok":true,"result":{"result":"nil","session":"s1"}}
stackup margin=-0.39000000000000057 assembles=false
geometry volume=34622.364526613404 tris=1764 dfm=4
fk x=1317.4787836862197 y=410.5666818525008
ik converged=true iters=4 err=0.0000007670661432009928
articulation frames=4
{"ok":true,"result":{"result":"nil","session":"s1"}}
```

## Exact blocker to live Soil notebooks

The canonical live image is still blocked:

1. **`loamd image eval` is closed vocabulary.** The existing
   `journals-domain-1212` image evaluates arbitrary Soil through the external
   runtime, but `loamd image eval` on the native image path only accepts
   `(inspect)`, `(call)`, `(clear)`, `(patch ...)`. It cannot accept notebook
   Soil source.
2. **The external image runtime uses `wasmtime` directly.** Its `soil-wasm.wasm`
   Host grants only WASI; it has no `fpl:engineering/native` import. It cannot
   link the native sidecar provider.
3. **`loam run` does not stream stdin.** A persistent external-image adapter
   that spawns `loam run soil-engineering` and keeps stdin open hangs waiting
   for EOF. A shell pipe that closes stdin works, which is why the one-shot
   trace above succeeds. This is not a live image transport.

Evidence: `artifacts/engineering-soil-1213/loam/` contains the attempted
`loamd` server and adapter; the adapter process and `loam run` child remain
blocked on stdin, and `image start` times out.

Required owner change, one of:

- add streaming stdin to the Loam command runner, or
- compose the provider import into the managed image runtime and expose the
  typed Soil binding there.

Until that exists, no Soil-only live notebook is claimed. No Python fallback
is presented as Soil.

## Visual evidence still valid only as renderer/browser evidence

The articulated full-bleed captures in
`vfs://fpl/artifacts/journals-transmog-provider-1213/robotics-articulated/`
are real standalone Chromium/WebGPU outputs from provider FK frames. They are
**not** evidence of a Soil notebook and are not claimed as such.

## Boundaries

- No broad restart, no managed image overwrite, no user-data change.
- Provider remains in isolated Loam roots.
- No FEA/CFD/CAM/manufacturing-release claim.
- Civil engineering only.
