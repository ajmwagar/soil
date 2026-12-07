# REPL presentation values

Status: optional DevEx increment, 2026-12-07. It does not change the compiler,
the evaluator, or the REPL's raw value.

A REPL result may be an ordinary native value plus a bounded presentation
descriptor and a text fallback:

```text
(:type repl-result
 :value NATIVE-VALUE
 :text "plain fallback"
 :presentation (:type presentation :kind image ...))
```

The image descriptor uses the existing content-addressed asset shape:

```text
(:asset ((:sha256 "64 lowercase hex")
         (:content_id "blake3:…")   ; optional VFS/MCP identity
         (:media_type "image/png")
         (:byte_length 39031)))
(:width 1200)
(:height 630)
(:alt "Soil OG")
(:inspect ((:session "repl") (:generation 1) (:ref "inspect:1:0")))
```

There is no URL, path, terminal escape, or unbounded byte payload in the guest
descriptor. The host must supply an authorized asset path and verify the digest
and length before presenting it. A missing presentation, unsupported MIME, bad
digest, bad bounds, or missing image backend leaves the text result and the raw
value intact.

## REPL

`tools/repl/main.soil` writes the complete `repl-result` as one S-expression line
on stdout when a presentation is present. Prompts and fallback text remain on the
REPL stream. A host adapter can parse that line directly; it does not need JSON or
a second protocol.

## Kitty

`tools/devex/kitty_present.py` validates the descriptor and host asset, delegates
capability negotiation to `kitten icat --detect-support`, uses an explicit
`--place` rectangle, and clears the image after the hold window. It never reads a
guest-provided URL or path.

## Remote VFS and MCP

`scripts/test-media-vfs-remote.sh` uses an existing SSH fleet route to an
explicit test node, creates only `/tmp/soil-media-*` VFS roots there, pulls the
ops/content through the existing `fungos-vfs` sync path, and fetches a real PNG
by workspace path. The content id is the VFS `blake3:` id; the local adapter
re-sniffs the media, re-hashes the bytes, and records the source node in the
inspection reference. There is no arbitrary path/URL read.

`tools/devex/mcp_media.py` accepts an already authorized MCP tool-result JSON and
only decodes inline `image` or `resource.blob` content. A resource URI alone is
refused, never fetched. The live Unibus MCP bridge was unavailable during this
slice, so the actual remote roundtrip used the VFS route rather than fabricated
MCP data; the MCP adapter is covered by an inline-content fixture.

## Frame fixture

`tools/devex/frame_sequence.py` plays a bounded PNG frame sequence in Kitty with
the `stream_id`, geometry and `frame_rate_millihz` metadata shape used by
`media.video_stream.v1`. It is explicitly a **fixture player**, not a live H.264
decoder: it has no codec dependency, uses explicit host-authorized frame files,
and skips late frames rather than queuing unbounded work. Cancellation clears
the Kitty images. The actual live media stream/decoder remains an owner follow-up.

## Neovim

`tools/devex/nvim/presentation.lua` is a normal-buffer adapter. It anchors a
fallback extmark at the result row and uses `vim.ui.img` or a `snacks.image`
`place` backend only when the running frontend exposes one. It does not use
`:terminal` passthrough and does not assume Neovide.

The installed Neovim in this environment exposes neither `vim.ui.img` nor
`snacks.image`, so the actual graphical Neovim image acceptance remains blocked;
the fallback extmark test is the supported result here.

## Reliability

- Actual compiler failure: `scripts/test-compile-condition.sh` invokes the
  existing bootstrapped compiler on `tests/call-arity-bad.soil`, captures the
  real stderr `call arity...`, and emits a native `compile-error` condition with
  abort/retry descriptors. The compiler itself is unchanged.
- Stale generation: presentation generators and Kitty host validation reject a
  descriptor whose inspection generation is behind the caller's current
  generation.
- Session reconnect: `core/repl-session.soil` supports `session/suspend` and
  `session/resume`/`session/reconnect`, preserving the client's pending input
  buffer and emitting a reconnect event.
- Fetch bounds: VFS/MCP adapters enforce the 8 MiB asset ceiling and refuse
  escaping paths/URIs.

## Tests

```sh
scripts/test-presentation.sh
scripts/test-compile-condition.sh
scripts/test-presentation-neovim.sh
scripts/test-presentation-kitty.sh   # actual Kitty window, if installed
```

The first two are headless. `scripts/test-media.sh` covers VFS/MCP normalization
and frame validation. `scripts/test-media-vfs-remote.sh` is the actual remote
Agora VFS roundtrip. The Kitty tests perform real graphics negotiation,
placement and cleanup in a Kitty window. Screenshot capture may be unavailable
without macOS Screen Recording permission; the adapter's own negotiated/placed/
cleared receipt is still collected.
