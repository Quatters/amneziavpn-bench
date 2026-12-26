import csv
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from bench.plan import distance, locations, read_origin
from bench.records import publish
from bench.report import (demo, followup_rounds, load, path_note, pilot_rounds, ranking, render,
                          service_matrix, sessions, summary, write_csv)


class ReportTests(unittest.TestCase):
    def test_queue(self):
        origin = ("Vladivostok", 43.115, 131.886)
        queue = locations(origin)
        self.assertEqual(len(queue), 67)
        self.assertEqual(len({row["id"] for row in queue}), len(queue))
        self.assertEqual([r["id"] for r in queue[:5]], ["KR", "JP", "HK", "PH", "VN"])
        self.assertEqual([r["id"] for r in queue if r["km"] is None], ["US-A", "US-B"])
        self.assertEqual(distance(43.115, 131.886, origin), 0)
        self.assertAlmostEqual(queue[0]["km"], 743, delta=2)

    def test_custom_or_missing_origin(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "origin.local.json"
            self.assertIsNone(read_origin(path))
            self.assertTrue(all(r["km"] is None for r in locations(None)))
            path.write_text('{"city":"Tokyo","lat":35.68,"lon":139.69}')
            first = locations(read_origin(path))[0]
            self.assertEqual((first["id"], first["km"]), ("JP", 0))
            for invalid in ('{}', '{"city":"A","lat":91,"lon":0}', '{"city":"A","lat":0,"lon":-190}'):
                path.write_text(invalid)
                with self.assertRaises(ValueError):
                    read_origin(path)

    def test_import_is_repeatable_and_skips_unfinished_results(self):
        with TemporaryDirectory() as tmp, closing(sqlite3.connect(":memory:")) as db:
            folder = Path(tmp)
            item = dict(next(demo()), version=1)
            publish(folder, item)
            (folder / "pending.part").write_text("{")
            for _ in range(2):
                self.assertEqual(load(db, folder), [item])

    def test_location_and_exit_names_stay_distinct(self):
        item = dict(next(demo()), location="GL", country="NL", session="example",
                    started="2026-12-26T10:00:00+00:00", ping=dict(sent=1, rtt_ms=[10]),
                    trace=dict(host="example.org", ip="192.0.2.1", hops=[" 1  *"]))
        html = render([item])
        self.assertEqual(html.count("GL · Greenland [WL]"), 6)
        self.assertEqual(html.count("NL · Netherlands"), 5)
        self.assertIn("GL · Greenland [WL] → NL · Netherlands", render([item], pilot=True))
        us = render([dict(item, location="US-LA", country="US")])
        self.assertIn("US-LA · United States West", us)
        self.assertIn("US · United States</td>", us)
        self.assertIn("DIRECT</td>", render([dict(item, location="DIRECT")]))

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
        self.assertIn("First hop: 2.0 ms", path_note(trace))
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

    def test_pilot_keeps_two_earliest_rounds_and_separates_followup(self):
        base = dict(next(demo()), ping=dict(sent=2, rtt_ms=[80, 90]), session="original")
        first = dict(base, started="2026-12-01T04:00:00+00:00")
        second = dict(base, started="2026-12-01T04:05:10+00:00")
        extra = dict(base, started="2026-12-01T04:10:00+00:00", session="followup")
        records = [second, extra, first, dict(first, location="JP", session="incomplete")]
        self.assertEqual(pilot_rounds(records), [first, second])
        self.assertEqual(next(sessions(records))["span_s"], 310)
        self.assertIn("5:10", render(records))
        self.assertIn("FIRST TWO ROUNDS", render(pilot_rounds(records), pilot=True))

    def test_fastest_service_must_be_a_vpn_with_all_replies(self):
        def item(location, ms):
            sample = dict(target="GitHub", ok=ms is not None, outcome="200" if ms else "timeout",
                          ttfb_ms=ms)
            return dict(location=location, country="KR", samples=[sample], ping=dict(sent=1, rtt_ms=[10]))

        records = [item("DIRECT", 50), item("KR", 80), item("KR", None), item("JP", 100)]
        html = service_matrix(ranking(records), summary(records))
        self.assertEqual(html.count('class="fast"'), 1)
        self.assertIn('class="fast">100', html)
        self.assertIn('class="miss">1/2', html)

    def test_followup_never_pools_short_runs_or_reuses_pilot(self):
        def run(session, start, count):
            return [dict(next(demo()), ping=dict(sent=1, rtt_ms=[1]), session=session,
                         started=f"2026-01-01T00:{i:02}:00+00:00") for i in range(start, start + count)]

        records = run("pilot", 0, 9) + run("short", 9, 5) + run("shorter", 14, 4)
        self.assertFalse(followup_rounds(records))
        first = run("long", 18, 10)
        records.extend(first + run("later", 28, 8))
        self.assertEqual(followup_rounds(list(reversed(records))), first[:8])
