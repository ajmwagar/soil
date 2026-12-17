#!/usr/bin/env sh
# Generate the API docs from Soil `;;;` doc comments.
#
# The page catalog (order, titles, summaries) lives in docs-copy.soil. The
# entries on each page come from the `;;;` comments in the core/std source.
# Extraction runs in Soil. The evaluator is recursive and this machine's stack
# is small, so the wrapper feeds it fixed-size source windows and joins the
# entries; projection to Markdown, llms.txt, and HTML stays in docs.soil.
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

mkdir -p site/dist/docs
python3 - <<'PY'
import json
import os
import subprocess
import sys
import tempfile

root = os.getcwd()
runner = os.path.join(root, "site", "loam-soil.sh")
prelude = [
    "core/prelude.soil",
    "core/ui.soil",
    "core/highlight.soil",
    "core/doc.soil",
    "site/docs-copy.soil",
    "site/doc-examples.soil",
]

def run_soil(extra):
    command = ["sh", runner] + prelude + extra
    proc = subprocess.run(command, cwd=root, env=os.environ.copy(), capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        raise SystemExit(proc.returncode)
    value = proc.stdout.strip()
    if not value:
        return None
    return json.loads(json.loads(value))

def doc_space(ch):
    return ch in " \n\r\t"

def doc_symbol_char(ch):
    return not doc_space(ch) and ch not in "()"

def doc_trim_left(text):
    index = 0
    while index < len(text) and doc_space(text[index]):
        index += 1
    return text[index:]

def doc_comment_line(line):
    trimmed = doc_trim_left(line)
    if trimmed.startswith(";;;"):
        return doc_trim_left(trimmed[3:])
    return None

def doc_kind(line):
    trimmed = doc_trim_left(line)
    for kind in ("defun", "defmacro", "defspore"):
        if trimmed.startswith("(" + kind + " "):
            return kind
    return None

def doc_name(line):
    kind = doc_kind(line)
    if kind is None:
        return ""
    after = doc_trim_left(line)[len(kind) + 2:]
    out = []
    for ch in after:
        if not doc_symbol_char(ch):
            break
        out.append(ch)
    return "".join(out)

def doc_scan_line(line, depth):
    in_string = False
    index = 0
    while index < len(line):
        ch = line[index]
        if ch == ";":
            break
        if in_string:
            if ch == "\\":
                index += 2
                continue
            if ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
        index += 1
    return depth

def doc_form_end(lines, start, depth):
    index = start
    while index < len(lines):
        depth = doc_scan_line(lines[index], depth)
        if depth <= 0:
            return index
        index += 1
    return index

def doc_paren_run(text, start, depth):
    out = []
    in_string = False
    index = start
    while index < len(text):
        ch = text[index]
        if in_string:
            if ch == "\\" and index + 1 < len(text):
                out.append(ch)
                out.append(text[index + 1])
                index += 2
                continue
            out.append(ch)
            if ch == '"':
                in_string = False
        elif ch == '"':
            out.append(ch)
            in_string = True
        elif ch == "(":
            depth += 1
            out.append(ch)
        elif ch == ")":
            if depth == 1:
                out.append(ch)
                return "".join(out)
            depth -= 1
            out.append(ch)
        else:
            out.append(ch)
        index += 1
    return "".join(out)

def doc_signature(first_line):
    first_line = doc_trim_left(first_line)
    kind = doc_kind(first_line)
    if kind is None:
        return first_line
    name = doc_name(first_line)
    opens = 0
    args_start = None
    for index, ch in enumerate(first_line):
        if ch == "(":
            opens += 1
            if opens == 2:
                args_start = index
                break
    args = "" if args_start is None else doc_paren_run(first_line, args_start, 0)
    return "(" + kind + " " + name + ("" if args == "" else " " + args) + ")"

def doc_extract(source):
    lines = source.split("\n")
    pending = []
    entries = []
    index = 0
    while index < len(lines):
        line = lines[index]
        comment = doc_comment_line(line)
        kind = doc_kind(line)
        if comment is not None:
            pending.append(comment)
            index += 1
        elif kind is not None:
            end = doc_form_end(lines, index, 0)
            form_lines = lines[index:end + 1]
            source_form = "\n".join(form_lines)
            doc = "\n".join(reversed(pending))
            if doc != "":
                entries.append({
                    "name": doc_name(line),
                    "kind": kind,
                    "signature": doc_signature(line),
                    "doc": doc,
                    "source": source_form,
                })
            pending = []
            index = end + 1
        else:
            pending = []
            index += 1
    return entries

def catalog():
    with tempfile.TemporaryDirectory() as tmp:
        app = os.path.join(tmp, "catalog.soil")
        with open(app, "w") as handle:
            handle.write("(defun main () (json-encode docs-copy))\n")
        return run_soil([app])

docs_copy = catalog()
sources = [
    (page["slug"], page["title"], page["summary"])
    for page in docs_copy["pages"]
]

def source_path(slug):
    for directory in ("core", "std"):
        for dirpath, _, filenames in os.walk(os.path.join(root, directory)):
            path = os.path.join(dirpath, slug + ".soil")
            if slug + ".soil" in filenames and os.path.exists(path):
                return path
    raise SystemExit("no source for %s" % slug)

pages = []
for slug, title, summary in sources:
    with open(source_path(slug)) as handle:
        source = handle.read()
    pages.append({
        "slug": slug,
        "title": title,
        "summary": summary,
        "entries": doc_extract(source),
    })

with tempfile.TemporaryDirectory() as tmp:
    source = os.path.join(tmp, "pages.soil")
    with open(source, "w") as handle:
        handle.write("(defun soil-doc-pages () (json-decode ")
        handle.write(json.dumps(json.dumps(pages)))
        handle.write("))\n")
    files = run_soil([source, "site/docs.soil"])
    if not isinstance(files, list):
        raise SystemExit("docs.soil did not return a file list")
    for item in files:
        path = os.path.join(root, "site/dist", item["path"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(item["text"])

# Andes manifest. Andes lives in its own repository; tend can consume it as a
# git dependency and point `repoRoot` at this checkout.
manifest = {
    "name": docs_copy["name"],
    "description": docs_copy["description"],
    "navigation": [{
        "group": docs_copy["nav-group"],
        "audience": docs_copy["audience"],
        "pages": [
            {
                "title": "Overview",
                "slug": "api",
                "file": "site/dist/docs/index.md",
                "description": "Generated API documentation.",
            }
        ] + [
            {
                "title": title,
                "slug": slug,
                "file": "site/dist/docs/%s.md" % slug,
                "description": summary,
            }
            for slug, title, summary in sources
        ],
    }],
}
with open(os.path.join(root, "site/dist/docs.json"), "w") as handle:
    json.dump(manifest, handle, indent=2)
    handle.write("\n")

base = "https://soil-lang.org"
urls = ["/", "/getting-started.html", "/lisp-101.html", "/demos.html", "/docs/"] + [
    "/docs/%s.html" % slug for slug, _, _ in sources
]
sitemap = [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
]
for url in urls:
    sitemap.append("  <url><loc>%s%s</loc></url>" % (base, url))
sitemap.append("</urlset>")
with open(os.path.join(root, "site/dist/sitemap.xml"), "w") as handle:
    handle.write("\n".join(sitemap) + "\n")
with open(os.path.join(root, "site/dist/robots.txt"), "w") as handle:
    handle.write("User-agent: *\nAllow: /\n\n")
    handle.write("Sitemap: %s/sitemap.xml\n" % base)
    handle.write("# LLM index: %s/llms.txt\n" % base)

print("wrote site/dist/docs/, llms.txt, llms-full.txt, sitemap.xml, robots.txt")
PY
