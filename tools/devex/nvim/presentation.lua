-- SPDX-License-Identifier: MIT OR Apache-2.0
-- Optional Neovim presentation adapter for Soil REPL results.
--
-- This is deliberately a normal-buffer adapter, not a :terminal passthrough.
-- The fallback is always ordinary text + an extmark. Image placement is used
-- only when the running frontend exposes a real image backend.
local M = {}

local function controls(text)
  return type(text) == "string" and text:find("[%z\1-\31\127]") ~= nil
end

function M.fallback(descriptor)
  if type(descriptor) ~= "table" then return "[presentation]" end
  local asset = descriptor.asset or {}
  local mime = asset.media_type or "application/octet-stream"
  local width = descriptor.width or "?"
  local height = descriptor.height or "?"
  local alt = descriptor.alt or ""
  if controls(alt) then alt = "" end
  return string.format("[%s %sx%s%s]", mime, width, height,
    alt ~= "" and (" · " .. alt) or "")
end

local function has_vim_ui_img()
  return type(vim.ui) == "table" and type(vim.ui.img) == "function"
end

local function snacks_backend()
  local ok, snacks = pcall(require, "snacks")
  if not ok or type(snacks) ~= "table" or type(snacks.image) ~= "table" then
    return nil
  end
  return snacks.image
end

-- Optional hooks are explicit. We do not guess at an image API's argument
-- shape: a frontend that provides `vim.ui.img` gets the descriptor directly;
-- a snacks backend is used only when it exposes `place`.
function M.place(descriptor, opts)
  opts = opts or {}
  if type(opts.place) == "function" then
    local ok, result = pcall(opts.place, descriptor)
    if ok then return "hook", result end
  end
  if has_vim_ui_img() then
    local ok, result = pcall(vim.ui.img, descriptor)
    if ok then return "vim.ui.img", result end
  end
  local image = snacks_backend()
  if image and type(image.place) == "function" then
    local ok, result = pcall(image.place, descriptor)
    if ok then return "snacks.image", result end
  end
  return "text", nil
end

-- Anchor the presentation at a buffer row without changing the raw result.
-- `result` is `{ value=..., text=..., presentation=... }` as returned by
-- tools/devex/presentation.soil. Returns the extmark id and selected backend.
function M.render_result(buf, row, result, opts)
  if not vim.api.nvim_buf_is_valid(buf) then error("invalid buffer") end
  local descriptor = type(result) == "table" and result.presentation or nil
  local fallback = M.fallback(descriptor)
  local backend, placed = M.place(descriptor, opts)
  local namespace = vim.api.nvim_create_namespace("soil-presentation")
  local virt = {{ fallback, "Comment" }}
  if backend ~= "text" then
    virt = {{ fallback .. " [" .. backend .. "]", "Comment" }}
  end
  local extmark = vim.api.nvim_buf_set_extmark(buf, namespace, row - 1, 0, {
    virt_text = virt,
    virt_text_pos = "eol",
    hl_mode = "combine",
  })
  return {
    extmark = extmark,
    backend = backend,
    fallback = fallback,
    placed = placed,
    value = type(result) == "table" and result.value or nil,
    inspect = descriptor and descriptor.inspect or nil,
  }
end

return M
