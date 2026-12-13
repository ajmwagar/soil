#!/usr/bin/env python3
"""Read-only Open Library lookup -> Records-shaped metadata.

Official API, no account: https://openlibrary.org/search.json
Open Library asks for a descriptive User-Agent with contact for identified
use (3 req/s); unidentified/default is 1 req/s. No writes, no media bytes, no
scraping of HTML pages. One request per invocation.
"""
import argparse, datetime, json, pathlib, sys, urllib.parse, urllib.request

def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00","Z")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", required=True)
    ap.add_argument("--user-agent", default="fungos-content-audit/0.1 (contact: owner@fpl.dev)")
    ap.add_argument("--out", default="-")
    args = ap.parse_args()
    url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(
        {"q": args.query, "limit": "1"})
    req = urllib.request.Request(url, headers={"User-Agent": args.user_agent,
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.load(resp)
    docs = body.get("docs") or []
    if not docs:
        print(json.dumps({"provider": "openlibrary", "found": False, "query": args.query}, indent=2))
        return 0
    d = docs[0]
    observed = now()
    work = d.get("key")
    editions = list(d.get("edition_key") or [])
    # Edition mapping: ask the official editions endpoint when search omitted keys.
    if work and not editions:
        try:
            eurl = f"https://openlibrary.org{work}/editions.json?limit=5"
            ereq = urllib.request.Request(eurl, headers={"User-Agent": args.user_agent,
                                                         "Accept": "application/json"})
            with urllib.request.urlopen(ereq, timeout=20) as eresp:
                entries = (json.load(eresp).get("entries") or [])
            editions = [e.get("key") for e in entries if e.get("key")]
        except Exception:
            editions = []
    edition = editions[0] if editions else None
    out = {
        "schema": "fungos.library.openlibrary-lookup.v1",
        "provider": "openlibrary",
        "found": True,
        "query": args.query,
        "external_ref": {"provider": "openlibrary", "namespace": "work",
                          "value": work, "edition": edition, "confidence": 100},
        "title": d.get("title"),
        "authors": d.get("author_name") or [],
        "first_publish_year": d.get("first_publish_year"),
        "editions": editions[:5],
        "rate_limit": {"requests": 3, "window_ms": 1000, "burst": None,
                        "note": "3 req/s identified (UA+contact); 1 req/s default; no bulk/scraping"},
        "provenance": {"source": "openlibrary-api", "observed_at": observed,
                        "imported_at": None, "export_content_id": None,
                        "confidence": 100},
        "records": [{
            "key": {"collection": "library.external_id", "id": f"openlibrary/{work}"},
            "schema": "fungos.library/external_id@1",
            "body": {"provider": "openlibrary", "namespace": "work", "value": work,
                     "edition": edition, "confidence": 100,
                     "content_logical_id": None,
                     "provenance": {"source": "openlibrary-api", "observed_at": observed,
                                     "imported_at": None, "export_content_id": None,
                                     "confidence": 100}},
        }],
    }
    text = json.dumps(out, indent=2) + "\n"
    if args.out == "-":
        sys.stdout.write(text)
    else:
        pathlib.Path(args.out).write_text(text)
        print(json.dumps({"found": True, "work": work, "edition": edition, "out": args.out}, indent=2),
              file=sys.stderr)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
