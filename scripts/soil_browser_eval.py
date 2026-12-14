#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Evaluate a Soil expression in the existing warm browser WASM runtime.

This is the shipped ``site/repl`` evaluator, not a second interpreter. It loads
the repository prelude plus explicitly named host-free libraries, evaluates one
bounded expression, and returns the printed result. Playwright only carries the
source and reads the result; the evaluation happens in WebAssembly in Chromium
(or WebKit when requested).

Use it to regenerate a scientific scene from the verified Tend library sources.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import http.server
import json
import pathlib
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_LIBS = ["core/prelude.soil", "core/json.soil", "lib/numerics.soil"]
FIXTURE = """<!doctype html><html><head><meta charset="utf-8"><title>Soil warm eval</title></head>
<body><pre id="out">booting</pre><script type="module">
const source = {source_json};
const libs = {libs_json};
try {{
  const mod = await import('/site/repl/soil_repl_wasm.js');
  await mod.default({{module_or_path:'/site/repl/soil_repl_wasm_bg.wasm'}});
  const parts = [];
  for (const path of libs) {{
    const response = await fetch(new URL('/' + path, location.origin), {{cache:'no-store'}});
    if (!response.ok) throw new Error(`${{path}} HTTP ${{response.status}}`);
    parts.push(await response.text());
  }}
  const session = new mod.Session(parts.join('\\n'));
  const started = performance.now();
  const result = session.eval(source);
  const elapsed = performance.now() - started;
  window.soilEval = {{ok:true,result,elapsed_ms:elapsed,libs}};
  document.getElementById('out').textContent = result;
}} catch (error) {{
  window.soilEval = {{ok:false,error:String(error),stack:error?.stack||null,libs}};
  document.getElementById('out').textContent = 'error: ' + error;
}}
</script></body></html>"""


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evaluate_expression(expression: str, libs=None, browser="chromium", timeout=90):
    """Run one expression in a real browser and return result + provenance."""
    from playwright.sync_api import sync_playwright

    libs = list(libs or DEFAULT_LIBS)
    missing = [path for path in libs if not (ROOT / path).is_file()]
    if missing:
        raise FileNotFoundError(f"missing Soil library source: {', '.join(missing)}")
    for path in libs:
        if not str(path).startswith(("core/", "lib/", "site/")):
            raise ValueError(f"library path is outside the verified source roots: {path}")
    scratch = pathlib.Path(tempfile.mkdtemp(prefix=".soil-browser-eval-", dir=str(ROOT / "artifacts")))
    fixture = scratch / "index.html"
    fixture.write_text(FIXTURE.format(source_json=json.dumps(expression), libs_json=json.dumps(libs)), encoding="utf-8")
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT)),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/{fixture.relative_to(ROOT)}"
    started = time.time()
    try:
        with sync_playwright() as playwright:
            if browser == "webkit":
                engine = playwright.webkit
                launch_args = {}
            else:
                engine = playwright.chromium
                launch_args = {"args": ["--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan", "--disable-vulkan-surface"]}
            browser_instance = engine.launch(headless=True, **launch_args)
            page = browser_instance.new_page(viewport={"width": 900, "height": 600})
            page.goto(url, wait_until="load")
            page.wait_for_function("window.soilEval !== undefined", timeout=timeout * 1000)
            evaluated = page.evaluate("window.soilEval")
            engine_name = browser_instance.browser_type.name
            version = browser_instance.version
            browser_instance.close()
    finally:
        server.shutdown()
        for child in scratch.glob("*"):
            child.unlink(missing_ok=True)
        scratch.rmdir()
    if not evaluated.get("ok"):
        raise RuntimeError(evaluated.get("error") or "browser Soil evaluation failed")
    return {
        **evaluated,
        "schema": "soil.browser_eval.receipt.v1",
        "engine": engine_name,
        "engine_version": version,
        "libs": [{"path": path, "sha256": _sha256(ROOT / path)} for path in libs],
        "wasm": {"path": "site/repl/soil_repl_wasm_bg.wasm", "sha256": _sha256(ROOT / "site/repl/soil_repl_wasm_bg.wasm")},
        "elapsed_wall_s": round(time.time() - started, 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--expression", help="Soil expression text")
    parser.add_argument("--expression-file", type=pathlib.Path)
    parser.add_argument("--lib", action="append", dest="libs")
    parser.add_argument("--browser", choices=["chromium", "webkit"], default="chromium")
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--output", type=pathlib.Path)
    args = parser.parse_args()
    if args.expression_file:
        expression = args.expression_file.read_text(encoding="utf-8")
    elif args.expression:
        expression = args.expression
    else:
        parser.error("provide --expression or --expression-file")
    result = evaluate_expression(expression, libs=args.libs, browser=args.browser, timeout=args.timeout)
    payload = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
