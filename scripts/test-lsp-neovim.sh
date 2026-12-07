#!/bin/sh
# Exercise soil-lsp through a real headless Neovim client.
#
# This is intentionally separate from tools/lsp/smoke.py: smoke.py checks the
# wire framing, while this checks that Neovim starts the Soil image, attaches a
# buffer, and receives document symbols, hover, and definition locations.
set -eu
cd "$(dirname "$0")/.."
ROOT=$PWD
WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
if [ ! -f "$WASM" ]; then
  WASM="$ROOT/../soil-rust/target/wasm32-wasip2/release/soil-wasm.wasm"
fi
if [ ! -f "$WASM" ]; then
  echo "test-lsp-neovim: missing soil-wasm.wasm; set SOIL_WASM" >&2
  exit 2
fi
if ! command -v nvim >/dev/null 2>&1; then
  echo "test-lsp-neovim: skip (nvim not installed)" >&2
  exit 0
fi

TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-nvim.XXXXXX")
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
export SOIL_ROOT="$ROOT" SOIL_WASM="$WASM" SOIL_NVIM_OUT="$TMP/out.json"
cat > "$TMP/client.lua" <<'LUA'
local root = vim.env.SOIL_ROOT
local wasm = vim.env.SOIL_WASM
local function path(rel) return root .. '/' .. rel end
local cmd = {
  'wasmtime', 'run', '--dir', root, wasm,
  '--prelude', path('core/prelude.soil'), '--call', 'lsp/main',
  path('std/bindings/wasi-io.generated.soil'),
  path('std/bindings/wasi-cli.generated.soil'),
  path('std/wasi/stdio.soil'),
  path('std/bindings/soil-index.generated.soil'),
  path('std/bindings/soil-vfs.generated.soil'),
  path('std/soil/index.soil'), path('std/soil/vfs.soil'),
  path('tools/lsp/protocol.soil'), path('tools/lsp/document.soil'),
  path('tools/lsp/workspace.soil'), path('tools/lsp/main.soil')
}
vim.cmd('cd ' .. vim.fn.fnameescape(root))
local id = vim.lsp.start({name='soil', cmd=cmd, root_dir=root})
assert(id, 'soil-lsp did not start')
local source = '/tmp/nvim-soil-lsp-test.soil'
vim.cmd('edit ' .. vim.fn.fnameescape(source))
local buf = vim.api.nvim_get_current_buf()
vim.api.nvim_buf_set_lines(buf, 0, -1, false, {
  ';;; Adds one.',
  '(defun inc (x) (+ x 1))',
  '(defun use () (inc 1))',
})
vim.lsp.buf_attach_client(buf, id)
vim.wait(1500)
local uri = vim.uri_from_bufnr(buf)
local function result(reply)
  if not reply then return nil end
  local first = reply[next(reply)]
  return first and first.result or nil
end
local symbols = result(vim.lsp.buf_request_sync(buf, 'textDocument/documentSymbol',
  {textDocument={uri=uri}}, 5000))
local hover = result(vim.lsp.buf_request_sync(buf, 'textDocument/hover',
  {textDocument={uri=uri}, position={line=2, character=15}}, 5000))
local definition = result(vim.lsp.buf_request_sync(buf, 'textDocument/definition',
  {textDocument={uri=uri}, position={line=2, character=15}}, 5000))
local function fail(message)
  io.stderr:write(message .. '\n')
  vim.cmd('cquit 1')
end
if not symbols or #symbols ~= 2 or symbols[1].name ~= 'inc' or symbols[2].name ~= 'use' then
  fail('documentSymbol failed: ' .. vim.inspect(symbols))
end
if not hover or not string.find(hover.contents.value, 'Adds one', 1, true) then
  fail('hover failed: ' .. vim.inspect(hover))
end
if not definition or definition.uri ~= uri or definition.range.start.line ~= 1 then
  fail('definition failed: ' .. vim.inspect(definition))
end
io.open(vim.env.SOIL_NVIM_OUT, 'w'):write(vim.json.encode({
  symbols=symbols, hover=hover, definition=definition,
}))
vim.cmd('qa!')
LUA
nvim --headless -u NONE -c "luafile $TMP/client.lua"
python3 - "$SOIL_NVIM_OUT" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
assert [s["name"] for s in data["symbols"]] == ["inc", "use"], data
assert "Adds one" in data["hover"]["contents"]["value"], data
assert data["definition"]["range"]["start"]["line"] == 1, data
print("soil-lsp Neovim: ok")
PY
