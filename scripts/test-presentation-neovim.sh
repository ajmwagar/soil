#!/bin/sh
# Headless Neovim adapter test. Visual placement is a separate test because the
# installed Neovim/front-end may not expose an image backend.
set -eu
cd "$(dirname "$0")/.."
TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-nvim-present.XXXXXX")
OUT="$TMP/out.json"
CLIENT="$TMP/client.lua"
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
cat > "$CLIENT" <<'LUA'
local module = dofile("tools/devex/nvim/presentation.lua")
local buf = vim.api.nvim_create_buf(false, true)
vim.api.nvim_buf_set_lines(buf, 0, -1, false, { "raw-result-line" })
local result = {
  value = "native-value",
  text = "[image/png 1200x630 · Soil OG]",
  presentation = {
    type = "presentation", kind = "image",
    asset = { sha256 = string.rep("a", 64), media_type = "image/png", byte_length = 39031 },
    width = 1200, height = 630, alt = "Soil OG",
    inspect = { session = "repl", generation = 7, ref = "inspect:7:1" },
  },
}
local rendered = module.render_result(buf, 1, result)
assert(rendered.extmark > 0, "missing extmark")
assert(rendered.backend == "text", "expected text fallback without backend")
assert(rendered.fallback:find("image/png", 1, true), "missing fallback")
assert(rendered.value == "native-value", "raw value lost")
assert(rendered.inspect.generation == 7, "inspect ref lost")
local namespace = vim.api.nvim_create_namespace("soil-presentation")
local mark = vim.api.nvim_buf_get_extmark_by_id(buf, namespace, rendered.extmark, { details = true })
assert(mark[3] and mark[3].virt_text and mark[3].virt_text[1][1]:find("image/png", 1, true), "missing virt_text")
io.open(vim.env.SOIL_NVIM_PRESENTATION_OUT, "w"):write(vim.json.encode({
  extmark = rendered.extmark, backend = rendered.backend,
  fallback = rendered.fallback, value = rendered.value,
  generation = rendered.inspect.generation,
}))
LUA
SOIL_NVIM_PRESENTATION_OUT="$OUT" nvim --headless -u NONE -c "luafile $CLIENT" -c 'qa!'
python3 - "$OUT" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
assert data["extmark"] > 0
assert data["backend"] == "text"
assert "image/png" in data["fallback"]
assert data["value"] == "native-value"
assert data["generation"] == 7
print("presentation Neovim headless: ok (text fallback; no image backend)")
PY
