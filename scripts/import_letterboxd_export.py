#!/usr/bin/env python3
"""Import a user's own official Letterboxd export into Records-shaped JSON.

Metadata-only: reads watched/ratings/diary/watchlist/reviews CSVs; no network,
no media bytes, no account, no write to live Records. The host may put the raw
export in VFS and pass its content id with --export-content-id.

Conflict rule: a differing field is never overwritten. If a local record is
newer, a `fungos.library/sync_conflict@1` record is emitted for the user to
resolve. The importer itself never decides a winner.
"""
import argparse, csv, datetime, json, pathlib, re, sys

PROVIDER = "letterboxd"

def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00","Z")

def slugify(title, year):
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return f"movie/{s}-{year}" if year else f"movie/{s}"

def parse_date(value):
    value = (value or "").strip()
    if not value: return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%SZ"):
        try: return datetime.datetime.strptime(value, fmt).replace(tzinfo=datetime.timezone.utc).isoformat().replace("+00:00","Z")
        except ValueError: pass
    return value

def rows(path):
    if not path.exists(): return []
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def norm(r, *names):
    for n in names:
        if n in r and r[n] is not None: return r[n].strip()
    return ""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--export-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--export-content-id", default=None, help="VFS content id of the raw export")
    ap.add_argument("--local", default=None, help="optional local state JSON for conflict detection")
    ap.add_argument("--imported-at", default=None)
    args = ap.parse_args()
    root = pathlib.Path(args.export_dir)
    imported_at = args.imported_at or now()
    local = json.load(open(args.local)) if args.local else {"records": {}}
    local_records = local.get("records", {})

    records = []
    conflicts = []
    seen = set()
    created = 0

    def provenance(source, observed_at, confidence=100):
        return {"source": source, "observed_at": observed_at or imported_at,
                "imported_at": imported_at, "export_content_id": args.export_content_id,
                "confidence": confidence}

    def add(collection, key, schema, body):
        records.append({"key": {"collection": collection, "id": key}, "schema": schema, "body": body})

    def content_for(name, year, uri, observed_at):
        lid = slugify(name, year)
        if lid in seen: return lid
        seen.add(lid)
        add("library.content", lid, "fungos.library/content@1", {
            "logical_id": lid, "kind": "movie", "title": name,
            "year": int(year) if year and year.isdigit() else None,
            "external_ids": [{"provider": PROVIDER, "namespace": "movie",
                              "value": uri or f"letterboxd:{name}:{year}",
                              "edition": None, "confidence": 100}],
            "provenance": provenance("letterboxd-export", observed_at),
        })
        ext = uri or f"letterboxd:{name}:{year}"
        add("library.external_id", f"{PROVIDER}/{ext}", "fungos.library/external_id@1", {
            "provider": PROVIDER, "namespace": "movie", "value": ext,
            "edition": None, "confidence": 100, "content_logical_id": lid,
            "provenance": provenance("letterboxd-export", observed_at),
        })
        return lid

    # watched.csv -> content + history + progress(completed)
    for r in rows(root / "watched.csv"):
        name, year, uri = norm(r,"Name"), norm(r,"Year"), norm(r,"Letterboxd URI")
        if not name: continue
        observed = parse_date(norm(r,"Date"))
        lid = content_for(name, year, uri, observed)
        created += 1
        add("library.history", f"{lid}/{observed or 'unknown'}", "fungos.library/history@1", {
            "logical_id": lid, "kind": "watched", "watched_at": observed,
            "rewatch": False, "tags": [], "provenance": provenance("letterboxd-export", observed),
        })
        add("library.progress", lid, "fungos.library/progress@1", {
            "logical_id": lid, "state": "completed", "percent": 100,
            "updated_at": observed, "provenance": provenance("letterboxd-export", observed),
        })

    # ratings.csv -> rating (conflict-aware)
    for r in rows(root / "ratings.csv"):
        name, year, uri = norm(r,"Name"), norm(r,"Year"), norm(r,"Letterboxd URI")
        rating = norm(r,"Rating")
        if not name or not rating: continue
        observed = parse_date(norm(r,"Date"))
        lid = content_for(name, year, uri, observed)
        try: value = float(rating)
        except ValueError: continue
        local_rating = (local_records.get(lid, {}) or {}).get("rating")
        if local_rating and local_rating.get("value") != value:
            local_at = local_rating.get("observed_at") or ""
            if local_at > (observed or ""):
                cid = f"{lid}/rating"
                conflicts.append({
                    "id": cid, "provider": PROVIDER, "field": "rating",
                    "local": str(local_rating.get("value")), "remote": str(value),
                    "local_observed_at": local_at, "remote_observed_at": observed,
                    "resolution": None,
                })
                add("library.sync_conflict", cid, "fungos.library/sync_conflict@1", conflicts[-1])
                continue
        add("library.rating", lid, "fungos.library/rating@1", {
            "logical_id": lid, "value": value, "scale": 5.0,
            "rated_at": observed, "provenance": provenance("letterboxd-export", observed),
        })

    # diary.csv -> history entries (rewatch/tags)
    for r in rows(root / "diary.csv"):
        name, year, uri = norm(r,"Name"), norm(r,"Year"), norm(r,"Letterboxd URI")
        if not name: continue
        watched = parse_date(norm(r,"Watched Date")) or parse_date(norm(r,"Date"))
        lid = content_for(name, year, uri, watched)
        rewatch = norm(r,"Rewatch").lower() in ("yes","true","1")
        tags = [t.strip() for t in norm(r,"Tags").split(";") if t.strip()]
        add("library.history", f"{lid}/{watched or 'unknown'}", "fungos.library/history@1", {
            "logical_id": lid, "kind": "watched", "watched_at": watched,
            "rewatch": rewatch, "tags": tags,
            "provenance": provenance("letterboxd-export", watched),
        })

    # watchlist.csv -> watchlist
    for r in rows(root / "watchlist.csv"):
        name, year, uri = norm(r,"Name"), norm(r,"Year"), norm(r,"Letterboxd URI")
        if not name: continue
        observed = parse_date(norm(r,"Date"))
        lid = content_for(name, year, uri, observed)
        add("library.watchlist", lid, "fungos.library/watchlist@1", {
            "logical_id": lid, "added_at": observed, "state": "watching",
            "provenance": provenance("letterboxd-export", observed),
        })

    # reviews.csv -> bounded review excerpt (metadata only; no media bytes)
    for r in rows(root / "reviews.csv"):
        name, year, uri = norm(r,"Name"), norm(r,"Year"), norm(r,"Letterboxd URI")
        if not name: continue
        observed = parse_date(norm(r,"Watched Date")) or parse_date(norm(r,"Date"))
        lid = content_for(name, year, uri, observed)
        review = norm(r,"Review")
        add("library.review", lid, "fungos.library/review@1", {
            "logical_id": lid, "excerpt": review[:280] if review else None,
            "has_review": bool(review), "watched_at": observed,
            "provenance": provenance("letterboxd-export", observed),
        })

    out = {
        "schema": "fungos.library.letterboxd-import.v1",
        "provider": PROVIDER,
        "export_content_id": args.export_content_id,
        "imported_at": imported_at,
        "summary": {"items": created, "created": created, "updated": 0,
                     "conflicts": len(conflicts), "skipped": 0,
                     "records": len(records)},
        "conflicts": conflicts,
        "records": records,
    }
    pathlib.Path(args.out).write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"summary": out["summary"], "conflicts": len(conflicts),
                      "out": args.out}, indent=2))

if __name__ == "__main__":
    main()
