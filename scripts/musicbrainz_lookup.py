#!/usr/bin/env python3
"""Read-only MusicBrainz lookup -> Records-shaped metadata.

Official API, no account: https://musicbrainz.org/ws/2/recording
Requirements: a descriptive User-Agent and at most 1 request/second on average.
This script makes one request; callers own pacing for batches. No writes, no
media bytes, no scraping.
"""
import argparse, datetime, json, pathlib, sys, time, urllib.error, urllib.parse, urllib.request

def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00","Z")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--artist", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--user-agent", default="fungos-content-audit/0.1 (contact: owner@fpl.dev)")
    ap.add_argument("--out", default="-")
    args = ap.parse_args()
    query = f'artist:"{args.artist}" AND recording:"{args.title}"'
    url = "https://musicbrainz.org/ws/2/recording?" + urllib.parse.urlencode(
        {"query": query, "fmt": "json", "limit": "1"})
    req = urllib.request.Request(url, headers={"User-Agent": args.user_agent,
                                               "Accept": "application/json"})
    body = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = json.load(resp)
            break
        except urllib.error.HTTPError as error:
            if error.code == 503 and attempt == 0:
                time.sleep(3)
                continue
            raise SystemExit(f"MusicBrainz unavailable: HTTP {error.code}")
    if body is None:
        raise SystemExit("MusicBrainz unavailable: no response")
    rec = (body.get("recordings") or [None])[0]
    if not rec:
        print(json.dumps({"provider": "musicbrainz", "found": False, "query": query}, indent=2))
        return 0
    mbid = rec.get("id")
    score = int(rec.get("score") or 0)
    artist = "".join(c.get("name","") + c.get("joinphrase","") for c in rec.get("artist-credit", []))
    observed = now()
    out = {
        "schema": "fungos.library.musicbrainz-lookup.v1",
        "provider": "musicbrainz",
        "found": True,
        "query": query,
        "external_ref": {"provider": "musicbrainz", "namespace": "track",
                          "value": mbid, "edition": None, "confidence": min(100, score)},
        "title": rec.get("title"),
        "artist": artist,
        "score": score,
        "rate_limit": {"requests": 1, "window_ms": 1000, "burst": None,
                        "note": "1 req/s average; descriptive User-Agent required"},
        "provenance": {"source": "musicbrainz-api", "observed_at": observed,
                        "imported_at": None, "export_content_id": None,
                        "confidence": min(100, score)},
        "records": [{
            "key": {"collection": "library.external_id", "id": f"musicbrainz/{mbid}"},
            "schema": "fungos.library/external_id@1",
            "body": {"provider": "musicbrainz", "namespace": "track", "value": mbid,
                     "edition": None, "confidence": min(100, score),
                     "content_logical_id": None,
                     "provenance": {"source": "musicbrainz-api", "observed_at": observed,
                                     "imported_at": None, "export_content_id": None,
                                     "confidence": min(100, score)}},
        }],
    }
    text = json.dumps(out, indent=2) + "\n"
    if args.out == "-":
        sys.stdout.write(text)
    else:
        pathlib.Path(args.out).write_text(text)
        print(json.dumps({"found": True, "mbid": mbid, "score": score, "out": args.out}, indent=2),
              file=sys.stderr)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
