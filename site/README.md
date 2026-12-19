# soil-lang.org

Design brief: [`DESIGN.md`](DESIGN.md).

The Soil landing page and getting-started guide, written as `.soil` views.

All landing/guide wording lives in `site/copy.soil`. `site/soil-lang.soil`
owns the shared landing structure and CSS; `site/getting-started.soil` owns the
guide. The inline UI examples live in `examples/ui/`.

The Lisp 101 book and interactive demos have their own copy in
`site/book-copy.soil` and use `site/soil-lang.soil` for shared chrome. Their
programs live in `examples/lisp/` and are generated into `site/lisp-code.soil`
by `site/gen-examples.py`.

Build the static site through Loam's command registry using the pinned
`soil-wasm` component (built from `bootstrap/soil-rust.commit`):

```sh
LOAM=/path/to/loam SOIL_COMMAND_ROOT=/path/to/commands ./site/build.sh
# or let the helper cache a command root from the component:
LOAM=/path/to/loam SOIL_WASM=/path/to/soil-wasm.wasm ./site/build.sh
# site/dist/index.html
# site/dist/getting-started.html
# site/dist/agents.html
# site/dist/lisp-101.html
# site/dist/demos.html
# site/dist/examples/*.html
```

`SOIL_COMMAND_ROOT` contains `soil/command.toml` (copy of
`site/soil-command.toml`) and `soil/module.wasm`. Sources are concatenated in
order and passed to `loam run --root ... soil --stdin --no-prelude --call main`.

Or build and serve locally:

```sh
LOAM=/path/to/loam SOIL_COMMAND_ROOT=/path/to/commands ./site/serve.sh
# open http://127.0.0.1:8000/
# after the first build: SKIP_BUILD=1 ./site/serve.sh
```

For live reload while editing Soil:

```sh
LOAM=/path/to/loam SOIL_COMMAND_ROOT=/path/to/commands ./site/dev.sh
# open http://127.0.0.1:8000/
```

The dev server watches `site/`, `core/`, `std/`, and `examples/ui/`, rebuilds
after changes, and reloads open pages.

The generated API pages come from the `;;;` comments in `core/` and `std/`. The page
catalog — order, titles, summaries — lives in `site/docs-copy.soil`.

## Deploy

GitHub Pages builds `.github/workflows/pages.yml` on every push to `master`.
The workflow checks out `ajmwagar/soil-rust` at
`bootstrap/soil-rust.commit`, builds the `soil-wasm` component for
`wasm32-wasip2`, installs the pinned Loam release via
`scripts/install-loam.sh` (verified against the pinned release SHA256SUMS
digest), registers the component as Loam's `soil` command, and renders the site
with `LOAM=... SOIL_COMMAND_ROOT=... ./site/build.sh`:

```sh
cargo build --release --locked --manifest-path soil-rust/Cargo.toml \
  -p soil-wasm --target wasm32-wasip2
sh scripts/install-loam.sh "$RUNNER_TEMP/loam"
LOAM="$RUNNER_TEMP/loam/bin/loam" SOIL_COMMAND_ROOT="$RUNNER_TEMP/loam-commands" \
  SOIL_DOCS=1 ./site/build.sh
```

`site/build.sh` writes `CNAME` (`soil-lang.org`) and `.nojekyll` into
`site/dist/`. Pages serves the uploaded artifact; `html_url` is
`https://soil-lang.org/` once DNS points at GitHub Pages.

Link checks are part of the Pages workflow:

```sh
node site/check-links.mjs site/dist
sh site/check-release.sh live
node site/check-links.mjs --base https://soil-lang.org
```

## Example runtime

Examples prefer the local `/__example` endpoint, which runs the real Soil
`update` and `view`. GitHub Pages is static, so `site/example.js` keeps one
small browser fallback per example. These are resilience code, not a second
implementation to extend: when the wasm evaluator can drive `update`/`view`,
remove the fallbacks rather than adding behavior to both paths.
