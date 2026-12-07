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

## Neovim

`tools/devex/nvim/presentation.lua` is a normal-buffer adapter. It anchors a
fallback extmark at the result row and uses `vim.ui.img` or a `snacks.image`
`place` backend only when the running frontend exposes one. It does not use
`:terminal` passthrough and does not assume Neovide.

The installed Neovim in this environment exposes neither `vim.ui.img` nor
`snacks.image`, so the actual graphical Neovim image acceptance remains blocked;
the fallback extmark test is the supported result here.

## Tests

```sh
scripts/test-presentation.sh
scripts/test-presentation-neovim.sh
scripts/test-presentation-kitty.sh   # actual Kitty window, if installed
```

The first two are headless. The Kitty test performs real graphics negotiation,
placement and cleanup in a Kitty window. Screenshot capture may be unavailable
without macOS Screen Recording permission; the adapter's own negotiated/placed/
cleared receipt is still collected.
