# Soil native WASM Spaces fixture

Host-free browser evaluation fixture for the existing soil-lang.org REPL
runtime. It is a static, runtime-only bundle: WASM evaluator, wasm-bindgen JS
loader, and the deployed Soil prelude. No Loam, no Journals service, no native
Director access, no private data, and no new infrastructure.

## What is here

| File | Purpose |
| --- | --- |
| `fixture.html` | Browser fixture. Runs 10 native Soil evaluations and writes `window.__SOIL_FIXTURE__`. |
| `runtime/soil_repl_wasm_bg.wasm` | Existing native Soil evaluator, `wasm32-unknown-unknown`. |
| `runtime/soil_repl_wasm.js` | Existing generated wasm-bindgen ES-module loader. |
| `runtime/prelude.soil` | Deployed soil-lang.org prelude pinned by hash. |
| `vfs-receipt.json` | Content-addressed manifest, provenance, ABI, test evidence, blockers. |
| `SHA256SUMS` | Hashes of the files above. |

## Exact JS/WASM ABI

The loader exports one class:

```js
import init, { Session } from "./runtime/soil_repl_wasm.js";
await init({ module_or_path: new URL("./runtime/soil_repl_wasm_bg.wasm", import.meta.url) });
const session = new Session(preludeString); // exports session_new(ptr,len) -> Session*
const text = session.eval(sourceString);    // exports session_eval(Session*,ptr,len) -> (ptr,len)
```

Exports: `memory`, `session_new`, `session_eval`, `__wbg_session_free`,
`__wbindgen_malloc`, `__wbindgen_realloc`, `__wbindgen_free`,
`__wbindgen_start`, `__wbindgen_externrefs`, `__abort_handler`,
`__instance_terminated`.

Imports: only the wasm-bindgen shim from `./soil_repl_wasm_bg.js`
(`__wbg___wbindgen_throw_4c88d8bf264fd984`,
`__wbindgen_init_externref_table`). There are no WASI, Loam, or browser-host
imports.

`session_eval` returns a WebAssembly multi-value `(i32 ptr, i32 len)` and the
generated JS decodes it as UTF-8. `Session` owns an internal
`Runtime` + `FakeHost`; each `Session` is independent.

## Provenance

The WASM `producers` section records:

- `rustc 1.98.1 (48a229cea 2026-09-01)` (matches local `rustc -Vv` exactly)
- `wasm-bindgen 0.2.130`
- `walrus 0.27.3`

Embedded crate/dependency versions: `anyhow 1.0.104`, `serde_json 1.0.154`,
`blake3 1.8.7`, `hashbrown 0.17.1`, `dlmalloc 0.2.13`,
`rustc-demangle 0.1.27`.

The evaluator symbols are `soil_repl_wasm::sexp` and `soil_repl_wasm::eval`
only; there is no Loam and no `soil-lang::lisp`/`wasm` compiler code in the
browser artifact. The evaluator behavior matches the native
`ajmwagar/soil-rust` `crates/soil-lang/src/{sexp,eval}.rs` at commit
`2d9360f` (2026-11-22 03:58:35 -0800), before `defpackage`/`try-eval` were
added. Feature probes confirm absence of `defpackage`, `try-eval`,
`keyword?`, `string?`, and step limits.

The `soil_repl_wasm` wrapper crate/Cargo manifest is not present in the
authorized checkouts or in the public `soil-rust` history. Therefore the
artifact's wrapper revision is **not proven**; only the native evaluator source
and recorded toolchain are pinned. The site artifact entered this repo at
`7ac5d95` (2026-11-22 05:36:15 -0800); its first version was added at
`3f2de16`.

## Verified results

WebKit 27.2 (Safari-UA, Playwright build 2388), 2026-12-09:

- Local fixture: **10/10 pass**, including arithmetic, `defun` recursion,
  strings, `map`/`lambda`, list length, JSON encode/decode, `string-join`, and
  `reverse`.
- Live `https://soil-lang.org/repl/` assets: **4/4 pass**, cross-origin module
  import + WASM + prelude fetch all succeeded.
- WASM response: `200`, `content-type: application/wasm`,
  `access-control-allow-origin: *`, hash matches the local artifact.
- Loader response: `200`, `content-type: application/javascript`,
  `access-control-allow-origin: *`.
- Prelude response: `200`, `content-type: application/octet-stream`,
  `access-control-allow-origin: *`.

The live canonical asset URLs are therefore usable by a browser fixture today:

```js
const BASE = "https://soil-lang.org/repl/";
const { default: init, Session } = await import(BASE + "soil_repl_wasm.js");
const prelude = await (await fetch(BASE + "prelude.soil")).text();
await init({ module_or_path: BASE + "soil_repl_wasm_bg.wasm" });
const session = new Session(prelude);
console.log(session.eval("(+ 1 2)")); // "3"
```

## Embed in Spaces

Serve this directory (or the R2 prefix) as static files and use the snippet
above with the chosen base URL. If staging to `files.fpl.dev`, replace `BASE`
with the immutable prefix, e.g.
`https://files.fpl.dev/soil/spaces/<runtime-sha256>/`, and keep the same
filenames. The fixture only needs `application/wasm`,
`application/javascript`, and `text/plain` (or
`application/octet-stream`) plus `Access-Control-Allow-Origin: *`.

## Blockers (actual)

1. **No authorized R2/`files.fpl.dev` write path was available.** No
   `R2_*`/Cloudflare environment variables, no `wrangler`, no `rclone`
   remotes, and no bucket/key convention in the authorized repos. Nothing was
   uploaded and no credentials were read.
2. **`files.fpl.dev` MIME/CORS for these objects is unverified.** Root returns
   `404`; `OPTIONS` preflight returns `403` with `vary: origin` and no
   `Access-Control-Allow-Origin`. A real staged object path is needed to
   certify it.
3. **Wrapper source is missing.** The native evaluator is pinned, but a
   byte-reproducible rebuild of `soil_repl_wasm` is not possible without the
   wrapper crate/Cargo manifest.
4. **The live prelude differs from the current repo build.** Live prelude
   `sha256 70b4a2…` is 44,773 bytes; concatenating the current
   `core/{prelude,url,json,date,ui,highlight}.soil` gives
   `sha256 13cfa1…` and 44,407 bytes. This fixture pins the live prelude.
5. **Safari itself was not available on this Linux host.** WebKit 27.2 with a
   Safari UA was used; actual macOS/iOS Safari remains unverified.
6. **Journals DevEx / Loam was not touched.** The existing
   `integrations/jupyter/soil-repl.provider.json` provider uses the native
   Loam image fence. This fixture is separate, host-free, and requires no
   service restart or Director change.
