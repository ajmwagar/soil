#!/usr/bin/env sh
# Build soil-lang.org and the inline examples from the Soil source in this repo.
# Rendering runs through Loam's command registry using the pinned soil-wasm
# component. Provide LOAM plus either SOIL_COMMAND_ROOT (containing
# soil/command.toml + soil/module.wasm) or SOIL_WASM (component path).
set -eu
cd "$(dirname "$0")/.."

if [ -z "${LOAM:-}" ]; then
  LOAM=$(command -v loam || true)
fi
if [ -z "$LOAM" ]; then
  echo "set LOAM to a Loam binary" >&2
  exit 1
fi
if [ -z "${SOIL_COMMAND_ROOT:-}" ] && [ -z "${SOIL_WASM:-}" ]; then
  echo "set SOIL_COMMAND_ROOT or SOIL_WASM for the Loam soil command" >&2
  exit 1
fi
export LOAM SOIL_COMMAND_ROOT="${SOIL_COMMAND_ROOT:-}" SOIL_WASM="${SOIL_WASM:-}"

run_soil() {
  output=$(mktemp)
  sh ./site/loam-soil.sh "$@" > "$output"
  python3 - "$output" <<'PY'
import sys
text = open(sys.argv[1]).read()
sys.stdout.write(text[:-4] if text.endswith("nil\n") else text)
PY
  rm -f "$output"
}

mkdir -p site/dist/examples
python3 site/gen-examples.py
cp site/loam.svg site/dist/loam.svg
cp site/site.js site/dist/site.js
cp site/example.js site/dist/examples/example.js
mkdir -p site/dist/repl
cp site/repl/soil_repl_wasm.js site/repl/soil_repl_wasm_bg.wasm site/dist/repl/
cat core/prelude.soil core/url.soil core/json.soil core/date.soil core/ui.soil core/highlight.soil > site/dist/repl/prelude.soil
cp site/repl.js site/dist/repl.js
cp site/repl-life.js site/dist/repl-life.js
cp site/repl-worker.js site/dist/repl-worker.js
cp site/docs.js site/dist/docs.js
cp site/strata.svg site/dist/strata.svg
cp site/favicon.svg site/dist/favicon.svg
cp site/og.png site/dist/og.png
cp site/install.sh site/port.txt site/dist/

run_soil \
  core/prelude.soil \
  core/ui.soil \
  core/highlight.soil \
  site/copy.soil \
  site/examples-code.soil \
  site/soil-lang.soil \
  site/build.soil \
  > site/dist/index.html

run_soil \
  core/prelude.soil \
  core/ui.soil \
  core/highlight.soil \
  site/copy.soil \
  site/soil-lang.soil \
  site/getting-started.soil \
  > site/dist/getting-started.html

run_soil \
  core/prelude.soil \
  core/ui.soil \
  core/highlight.soil \
  site/copy.soil \
  site/soil-lang.soil \
  site/agents.soil \
  > site/dist/agents.html

run_soil \
  core/prelude.soil \
  core/ui.soil \
  core/highlight.soil \
  site/copy.soil \
  site/book-copy.soil \
  site/lisp-code.soil \
  site/soil-lang.soil \
  site/lisp-101.soil \
  > site/dist/lisp-101.html

run_soil \
  core/prelude.soil \
  core/ui.soil \
  core/highlight.soil \
  site/copy.soil \
  site/book-copy.soil \
  site/lisp-code.soil \
  site/soil-lang.soil \
  site/demos.soil \
  > site/dist/demos.html

for slug in counter todo calculator tictactoe tabs form; do
  run_soil \
    core/prelude.soil \
    core/ui.soil \
    core/highlight.soil \
    examples/ui/prelude.soil \
    "examples/ui/$slug.soil" \
    "site/pages/$slug.soil" \
    > "site/dist/examples/$slug.html"
done

if [ "${SOIL_DOCS:-1}" = "1" ]; then
  site/docs.sh
fi
python3 site/enhance.py
printf "soil-lang.org\n" > site/dist/CNAME
touch site/dist/.nojekyll
echo "wrote site/dist/"
