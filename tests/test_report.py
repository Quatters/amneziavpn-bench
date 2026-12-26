import csv
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from bench.plan import distance, locations
from bench.records import publish
from bench.report import demo, load, path_note, ranking, render, summary, write_csv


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

    def test_ping_summary_separates_rounds_and_handles_loss(self):
        item = next(demo())
        a = dict(item, ping=dict(sent=12, rtt_ms=list(range(10))))
        b = dict(item, ping=dict(sent=10, rtt_ms=list(range(100, 110))))
        offline = dict(item, location="DIRECT", ping=dict(sent=15, rtt_ms=[]))
        scores = ranking([item, a, b, offline])
        self.assertEqual(scores[0]["sent"], 22)
        self.assertEqual(scores[0]["replies"], 20)
        self.assertEqual(scores[0]["p95"], 108)
        self.assertEqual(scores[0]["variation"], 1)
        self.assertIsNone(scores[1]["median"])
        self.assertIn("100.0%", render([offline]))

    def test_paths_do_not_bridge_hidden_routers(self):
        trace = dict(ip="192.0.2.1", hops=[" 1  10.0.0.1  2.000 ms", " 2  *",
                                         " 3  10.0.0.2  160.123 ms", " 4  10.0.0.3  180.123 ms"])
        self.assertIn("Partial path", path_note(trace))
        self.assertIn("3 → 4 (+20.0 ms)", path_note(trace))
        trace["hops"].append(" 5  192.0.2.1  165.123 ms")
        self.assertIn("Destination replied", path_note(trace))

    def test_csv_contains_aggregates_only(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "services.csv"
            item = dict(next(demo()), exit_ip="192.0.2.2")
            write_csv(path, summary([item]))
            with path.open() as src:
                rows = list(csv.DictReader(src))
            self.assertEqual(len(rows), 3)
            self.assertNotIn("exit_ip", rows[0])
            self.assertEqual(rows[0]["median"], "170")
