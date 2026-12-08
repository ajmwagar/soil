# Soil DevEx

Native developer-tooling data and protocol for Soil. This is the non-JSON-RPC
side of the edit loop:

```text
tools/devex/protocol.soil    line-oriented S-expression request/response
tools/devex/main.soil        stdio server for the protocol
tools/devex/inspector.soil   value inspection and local observers
tools/devex/condition.soil   structured conditions and restarts
tools/devex/presentation.soil optional bounded presentation values
tools/devex/nvim/presentation.lua  normal-buffer Neovim fallback/backend
tools/devex/media_fetch.py  VFS content reference -> native result
tools/devex/mcp_media.py    inline MCP image/resource -> native result
tools/devex/frame_sequence.py  bounded PNG fixture player
tools/devex/compile_condition.py  actual compiler failure -> native condition
```

Neovim uses `tools/lsp` for LSP. The REPL, inspector, and scripted clients use
these modules directly, so they do not have to encode Soil values as JSON.

## Protocol

One request or response per line:

```text
(request ID METHOD ARG ...)
(response ID ok VALUE)
(response ID error CONDITION)
```

Methods in this slice:

```text
diagnostics SOURCE
symbols SOURCE
definition NAME SOURCE
inspect SOURCE
execute SOURCE [STEPS]
condition KIND MESSAGE OFFSET
```

`inspect` reads one form and returns an inspector projection; it does not
evaluate the form. `execute` sends the complete SOURCE string through the
shared native typed execution boundary (`core/repl.soil` -> `try-load`). The
native reader handles multiple forms, multiline forms, strings, and comments.
Success is `(response ID ok ((:type repl-result) ...))`, including `nil`;
failure is `(response ID error ((:type condition) (:kind load-error) ...))`.
A failed execution is atomic and the next request can use the same image.
Unknown methods return a structured `unsupported-method` condition with `abort`
and `retry` restarts.

Run the server:

```sh
wasmtime run --dir . ~/.local/share/soil/current/bin/soil-wasm.wasm \
  --prelude core/prelude.soil --call main \
  std/bindings/wasi-io.generated.soil \
  std/bindings/wasi-cli.generated.soil std/wasi/stdio.soil \
  core/repl.soil tools/devex/audio.soil tools/lsp/protocol.soil tools/lsp/document.soil tools/lsp/analyze.soil \
  tools/devex/presentation.soil tools/devex/condition.soil \
  tools/devex/inspector.soil tools/devex/protocol.soil tools/devex/main.soil
```

## Inspector

`inspect/value` returns `(:kind :text :slots ...)` for `nil`, strings, symbols,
atoms, records, and lists. Slots carry their index (or record key), the original
value, and a rendered text form.

## Observers

`observer/new`, `observer/subscribe`, `observer/notify`, and
`observer/unsubscribe` implement a local Smalltalk-style `changed:` loop. The
notification is ordinary data; there is no second global event bus.

## Conditions

`condition/make` and its constructors return:

```text
(:type condition :kind KIND :message TEXT :data DATA :restarts RESTARTS)
```

`condition/from-diagnostic` adapts LSP diagnostics, while
`condition/from-offset` is for reader failures. Handlers are pure functions
returning either a restart name or `(ok VALUE)`.

## Tests

```sh
scripts/test-devex.sh
scripts/test-repl-typed.sh
scripts/test-lsp-neovim.sh
```

`test-devex.sh` runs the Soil corpus and the real line protocol through stdio.
`test-repl-typed.sh` drives the actual terminal REPL through multiline forms,
comments, strings, multiple forms, nil, a typed error, and recovery.
`test-lsp-neovim.sh` starts the LSP through headless Neovim and checks symbols,
hover, and definition. Both require `wasmtime`; the Neovim test skips when
`nvim` is absent.

## Presentation

REPL results can carry an optional bounded image descriptor, text fallback and
generation-scoped inspection reference. Descriptors contain content hashes, not
URLs or paths; host adapters verify an explicitly supplied asset. VFS content ids and inline
MCP image/resource content can be normalized; MCP resource URIs are refused
rather than fetched. See [`docs/presentation.md`](../../docs/presentation.md).

`frame_sequence.py` is a bounded fixture player for Kitty. It is not a live
`media.video_stream.v1` decoder; live playback remains an owner follow-up.

## Shared rich results

`presentation/plain-result` and the rich constructors keep one result shape for
the terminal REPL, sessions, and host adapters:

```text
(:type repl-result :value VALUE :text "plain fallback" :presentation DESC)
```

Rich descriptors currently cover:

```text
json      application/json                    bounded JSON text
table     application/vnd.soil.table+json     headers + equal-width rows
svg       image/svg+xml                       bounded, script/event/external-ref free
audio     audio/wav                           bounded PCM WAV base64 or VFS artifact
image     image/png|jpeg|webp|gif             existing content-addressed asset
artifact  safe MIME from the VFS              path + sha256 + byte length
```

`tools/devex/audio.soil` generates a deterministic sine WAV, header/PCM bytes,
base64, SVG plot points, and table rows in pure Soil. No host math library or
Python evaluator is used. The WAV descriptor is bounded; the Jupyter host
decodes it, checks RIFF/WAVE/PCM fields and declared rate/channels/bits/size,
then emits standard `audio/wav` plus fixed `<audio controls>` HTML. A VFS audio
artifact goes through the same digest/length/MIME checks.

`presentation/validate` validates every kind before a host sees it. The terminal
uses `:text`; the Jupyter host maps `:presentation` to `text/plain` plus one safe
MIME rendering. JSON is parsed host-side, tables are escaped host-side, SVG is
rejected unless it is passive, and VFS artifacts are read through an explicitly
configured owner root (`SOIL_JUPYTER_VFS_ROOT`), then checked for digest, byte
length, and sniffed MIME. A failed check falls back to `text/plain`; no URL,
arbitrary path, or HTML is rendered. This keeps rich output independent of the
syntax-highlighting metadata.

`compile_condition.py` invokes the existing compiler CLI and preserves its exact
stderr as a native `compile-error` condition with abort/retry descriptors. It
does not change the compiler or invent spans. Stale presentation generations are
rejected by the host adapter; REPL sessions preserve pending buffers across
suspend/resume.

Disassembly remains optional and is not part of this slice.
