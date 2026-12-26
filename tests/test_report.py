import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from bench.plan import distance, locations
from bench.records import publish
from bench.report import demo, load, render, summary


class ReportTests(unittest.TestCase):
    def test_queue(self):
        queue = locations()
        self.assertEqual(len(queue), 61)
        self.assertEqual(len({row["id"] for row in queue}), len(queue))
        self.assertEqual([r["id"] for r in queue[:5]], ["KR", "JP", "TW", "HK", "PH"])
        self.assertEqual(distance(43.115, 131.886), 0)
        self.assertAlmostEqual(queue[0]["km"], 743, delta=2)

    def test_import_is_repeatable_and_skips_unfinished_results(self):
        with TemporaryDirectory() as tmp, closing(sqlite3.connect(":memory:")) as db:
            folder = Path(tmp)
            item = dict(next(demo()), version=1)
            publish(folder, item)
            (folder / "pending.part").write_text("{")
            for _ in range(2):
                self.assertEqual(load(db, folder), [item])

    def test_failures_affect_rate_but_not_timing(self):
        row = next(r for r in summary(demo()) if r["target"] == "GitHub" and r["location"] == "KR")
        self.assertEqual((row["passed"], row["total"]), (23, 24))
        self.assertEqual((row["median"], row["p95"]), (194, 214))

    def test_empty_small_and_failed_samples(self):
        self.assertIn("No rounds", render([]))
        item = next(demo())
        item["samples"][0].update(ok=False, outcome="<timeout>", ttfb_ms=None)
        rows = list(summary([item]))
        self.assertTrue(all(r["p95"] is None for r in rows))
        self.assertIsNone(rows[0]["median"])
        self.assertIn("&lt;timeout&gt;", render([item]))
        self.assertIn("SYNTHETIC", render([item], synthetic=True))
