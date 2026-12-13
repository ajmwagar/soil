#!/usr/bin/env python3
"""Validate a backend-independent content manifest and emit Records-shaped
catalog records. Metadata-only; no network, no VFS write, no provider call."""
import argparse, json, pathlib, sys

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--out", default="-")
    args = ap.parse_args()
    m = json.load(open(args.manifest))
    for field in ("schema", "logical_id", "kind", "title", "license", "variants"):
        if field not in m:
            raise SystemExit(f"manifest missing {field}")
    if not m["variants"]:
        raise SystemExit("manifest has no variants")
    records = [{
        "key": {"collection": "library.content", "id": m["logical_id"]},
        "schema": "fungos.library/content@1",
        "body": {
            "logical_id": m["logical_id"], "kind": m["kind"], "title": m["title"],
            "license": m["license"], "attributes": m.get("attributes", []),
            "requirements": m.get("requirements", []),
            "variants": [v["variant_id"] for v in m["variants"]],
            "provenance": {"source": "manifest", "observed_at_ms": 0,
                            "imported_at_ms": None, "export_content_id": None,
                            "attribution": None, "confidence": 100},
        },
    }]
    seen = set()
    for v in m["variants"]:
        cid = v.get("content_id", "")
        if not cid.startswith("blake3:") or len(cid) != 71:
            raise SystemExit(f"invalid content id for {v.get('variant_id')}")
        if cid in seen:
            raise SystemExit(f"duplicate content id {cid}")
        seen.add(cid)
        records.append({
            "key": {"collection": "library.content_variant", "id": f'{m["logical_id"]}/{v["variant_id"]}'},
            "schema": "fungos.library/content_variant@1",
            "body": {"logical_id": m["logical_id"], "variant_id": v["variant_id"],
                     "kind": v.get("kind"), "label": v.get("label"),
                     "content_id": cid, "size": v.get("size"),
                     "media_type": v.get("media_type"),
                     "requirements": v.get("requirements", []),
                     "properties": v.get("properties", [])},
        })
        records.append({
            "key": {"collection": "library.external_id", "id": f'{m["logical_id"]}/{v["variant_id"]}'},
            "schema": "fungos.library/external_id@1",
            "body": {"provider": "manifest", "namespace": v.get("kind", "other"),
                     "value": v["variant_id"], "edition": None,
                     "confidence": 100, "content_logical_id": m["logical_id"]},
        })
    out = {"schema": "fungos.library.content-catalog.v1", "metadata_only": True,
           "logical_id": m["logical_id"], "records": records}
    text = json.dumps(out, indent=2) + "\n"
    if args.out == "-": sys.stdout.write(text)
    else: pathlib.Path(args.out).write_text(text)
    print(json.dumps({"logical_id": m["logical_id"], "variants": len(m["variants"]),
                      "records": len(records), "out": args.out}, indent=2), file=sys.stderr)

if __name__ == "__main__": main()
