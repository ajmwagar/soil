# SPDX-License-Identifier: MIT OR Apache-2.0
"""Deterministic transform tests for the live Hysteresis projection."""
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

try:
    import hysteresis_kernel as h
except ImportError as exc:  # pragma: no cover - optional integration deps
    h = None
    IMPORT_ERROR = exc


def snapshot():
    return {
        "desktop": "fpl", "book": "fpl/avery/marbles", "records_root": "/records",
        "read_at_ms": 1000, "cache_age_ms": 0, "cached": False, "pages": 1,
        "entries": 6, "revision": 900,
        "freshness": {"read_at": "2026-01-01T00:00:00+00:00", "source_revision_ms": 900,
                      "stale_after_ms": 15000, "note": "test"},
        "project_catalog": {"sources": ["project.json", "model-project.json"], "errors": [], "projects": {
            "verk-social-1": {"id": "verk-social-1", "name": "Verk Social-1 model project",
                              "parent": "verk", "live": False, "sources": ["project.json"],
                              "marble_tasks": {"dataset": "verk-1", "execution": "verk-2", "release": "verk-3"}},
        }},
        "projects": {
            "verk": {"id": "verk", "record": {"slug": "verk"}, "total": 3,
                     "counts": {"open": 2, "review": 0, "blocked": 1, "in_progress": 0, "deferred": 0, "closed": 0},
                     "last_issue_update_ms": 900, "last_event_ms": 900},
            "mycelium": {"id": "mycelium", "record": {"slug": "mycelium"}, "total": 2,
                         "counts": {"open": 1, "review": 1, "blocked": 0, "in_progress": 0, "deferred": 0, "closed": 0},
                         "last_issue_update_ms": 800, "last_event_ms": 800},
        },
        "project_ids": ["mycelium", "verk"],
        "issues": [
            {"id": "verk-1", "project": "verk", "title": "Social-1 manifest", "description": "", "status": "open", "updated_at": 900},
            {"id": "verk-2", "project": "verk", "title": "Social-1 eval", "description": "", "status": "open", "updated_at": 850},
            {"id": "verk-3", "project": "verk", "title": "blocked task", "description": "", "status": "blocked", "updated_at": 800},
            {"id": "my-1", "project": "mycelium", "title": "other", "description": "", "status": "open", "updated_at": 700},
            {"id": "my-2", "project": "mycelium", "title": "other", "description": "", "status": "review", "updated_at": 600},
        ],
        "events": [{"issue_id": "verk-1", "event": "created", "ts": int(time.time())},
                   {"issue_id": "verk-3", "event": "closed", "ts": int(time.time())}],
        "dependencies": [], "image": {"ok": True},
    }


@unittest.skipIf(h is None, "anywidget/traitlets not installed")
class HysteresisTransformTest(unittest.TestCase):
    def test_desktop_spec_joins_project_ids_and_counts(self):
        spec = h.desktop_spec(snapshot())
        self.assertEqual(spec["schema"], "soil.mu.plot.v1")
        points = spec["series"][0]["points"]
        self.assertEqual([p["id"] for p in points], ["verk", "mycelium"])
        self.assertEqual(points[0]["y"], 3)
        labels = [row["label"] for row in spec["table"]]
        self.assertIn("source read", labels)
        self.assertIn("verk", labels)
        self.assertIn("mycelium", labels)

    def test_social_1_uses_exact_child_identity_and_parent_rollup(self):
        spec = h.project_detail_spec(snapshot(), "Social-1")
        self.assertIn("selected child dashboard", spec["title"])
        self.assertEqual(spec["table"][0]["label"], "Social-1 → verk-social-1")
        self.assertEqual(spec["table"][1]["x"], "fixture-only")
        self.assertEqual(spec["table"][2]["label"], "verk")
        self.assertEqual(spec["table"][2]["x"], 3)
        exact = {row["label"]: row["x"] for row in spec["table"] if row["series"] == "verk-social-1 exact"}
        self.assertEqual(exact["open"], 2)
        self.assertEqual(exact["blocked"], 1)
        self.assertIn("no keyword ownership", spec["source"])

    def test_tree_shows_fpl_verk_social1_and_exact_task_linkage(self):
        spec = h.tree_spec(snapshot())
        self.assertEqual(spec["title"], "FPL → Verk → Social-1")
        labels = [row["label"] for row in spec["table"]]
        self.assertIn("FPL Desktop", labels)
        self.assertIn("  Verk", labels)
        self.assertIn("    Social-1", labels)
        self.assertIn("    exact Marbles IDs", labels)
        self.assertEqual([p["y"] for p in spec["series"][0]["points"]], [3, 3])

    def test_social_1_without_project_record_reports_exact_gap_not_keyword_match(self):
        snap = snapshot()
        snap["project_catalog"] = {"sources": [], "errors": [], "projects": {}}
        spec = h.project_detail_spec(snap, "Social-1")
        self.assertIn("unavailable", spec["title"])
        self.assertEqual(spec["table"][0]["x"], "unavailable")
        self.assertIn("no project catalog entry", spec["table"][0]["y"])
        self.assertIn("no keyword ownership", spec["source"])

    def test_activity_uses_real_event_buckets(self):
        spec = h.activity_spec(snapshot(), 14)
        self.assertEqual(spec["kind"], "line")
        totals = {series["name"]: sum(point["y"] for point in series["points"]) for series in spec["series"]}
        self.assertEqual(totals["created"], 1)
        self.assertEqual(totals["closed"], 1)
        self.assertEqual(len(spec["table"]), 28)

    def test_form_regexes_reject_arbitrary_source(self):
        self.assertTrue(h.DESKTOP.match('(hysteresis/desktop "fpl")'))
        self.assertTrue(h.TREE.match('(hysteresis/tree "fpl")'))
        self.assertTrue(h.PROJECT.match('(hysteresis/project "Social-1")'))
        self.assertTrue(h.ACTIVITY.match('(hysteresis/activity "fpl" 14)'))
        for source in ('(println "x")', '(hysteresis/desktop "personal") extra',
                       '(hysteresis/activity "fpl" 14) extra'):
            self.assertFalse(h.DESKTOP.match(source) or h.PROJECT.match(source) or h.ACTIVITY.match(source) or h.TREE.match(source))


if __name__ == "__main__":
    unittest.main()
