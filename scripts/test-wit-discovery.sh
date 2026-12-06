#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
TMP=$(mktemp -d "${TMPDIR:-/tmp}/wit-discovery.XXXXXX")
trap 'rm -rf "$TMP"' EXIT HUP INT TERM

cat > "$TMP/reader.wit" <<'WIT'
// A tiny resource fixture.
package test:reader@0.1.0;

interface api {
  /// A cursor owns one read position.
  resource cursor {
    /// Advance the cursor.
    next: func() -> option<string>;
  }

  /// Open a cursor.
  open: func(name: string) -> result<own<cursor>, string>;

  /// Peek through a borrowed cursor.
  peek: func(cursor: borrow<cursor>) -> string;
}

world guest {
  import api;
}
WIT

"$ROOT/scripts/wit-discovery.py" --root fixture="$TMP" > "$TMP/fixture.json"
python3 - "$TMP/fixture.json" <<'PY'
import json, sys
manifest = json.load(open(sys.argv[1]))
assert manifest["schema"] == "soil.wit.discovery@1"
package = manifest["packages"][0]
assert package["name"] == "test:reader@0.1.0"
interface = package["interfaces"][0]
assert interface["grant"] == "test:reader"
resource = interface["resources"][0]
assert resource["name"] == "cursor"
assert resource["drop"] == "implicit-on-owned-handle"
assert any("own<cursor>" in f["signature"] for f in interface["functions"])
assert any("borrow<cursor>" in f["signature"] for f in interface["functions"])
assert resource["methods"][0]["docs"] == "Advance the cursor."
assert package["source"]["files"][0].endswith("reader.wit")
assert package["source"]["digest"].startswith("sha256:")
PY

mkdir -p "$TMP/a" "$TMP/b" "$TMP/conflict"
cp "$TMP/reader.wit" "$TMP/a/reader.wit"
cp "$TMP/reader.wit" "$TMP/b/reader.wit"
"$ROOT/scripts/wit-discovery.py" --root a="$TMP/a" --root b="$TMP/b" > "$TMP/multi.json"
python3 - "$TMP/multi.json" <<'PYMULTI'
import json, sys
package = json.load(open(sys.argv[1]))["packages"][0]
assert package["providers"] == ["a", "b"], package["providers"]
PYMULTI

cp "$TMP/reader.wit" "$TMP/conflict/reader.wit"
sed -i.bak 's/Advance the cursor/Retreat the cursor/' "$TMP/conflict/reader.wit"
if "$ROOT/scripts/wit-discovery.py" --root a="$TMP/a" --root conflict="$TMP/conflict" >/dev/null 2>"$TMP/conflict.err"; then
    echo "test-wit-discovery: different bytes for one package were merged" >&2
    exit 1
fi
grep -q 'conflicting sources' "$TMP/conflict.err"

"$ROOT/scripts/wit-discovery.py" --root soil="$ROOT/wit" > "$TMP/soil.json"
python3 - "$TMP/soil.json" <<'PYHTTP'
import json, sys
packages = {p["name"]: p for p in json.load(open(sys.argv[1]))["packages"]}
http = packages["soil:http@0.2.0"]
open_fn = next(fn for i in http["interfaces"] for fn in i["functions"] if fn["name"] == "open")
assert "own<response-stream>" in open_fn["signature"], open_fn
assert "soil:inference@0.4.0" in packages
PYHTTP
if ! diff -u "$ROOT/wit/discovery.json" "$TMP/soil.json"; then
    echo "test-wit-discovery: checked-in wit/discovery.json is stale" >&2
    exit 1
fi
echo "test-wit-discovery: ok"
