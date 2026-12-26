import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from bench.guest import TARGETS
from bench.site import FILES, build_site


def fixture():
    samples = [dict(target=name, method="HEAD", outcome=str(accepted[0]), ok=True,
                    ip="192.0.2.21", interface="utun90", ttfb_ms=123.4567, tcp_ms=10.2345)
               for name, _, _, accepted in TARGETS]
    return [dict(location="NL", country="NL", started=f"2026-01-01T00:{i:02}:00+00:00",
                 exit_ip="192.0.2.20", session="private-session" if i < 2 else "other-session",
                 ping=dict(sent=15, rtt_ms=[13.12345] * 15, ip="192.0.2.22"),
                 trace=dict(host="private-host", ip="192.0.2.23", hops=["private-hop"]),
                 ingress=dict(host="secret", ip="192.0.2.24", hops=["secret-hop"]),
                 samples=[s.copy() for s in samples]) for i in range(10)]


class SiteTests(unittest.TestCase):
    def test_public_outputs_exclude_private_fields_and_stale_pages(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            records = fixture()
            build_site(records, out)
            self.assertEqual({p.name for p in out.iterdir()}, FILES)
            text = "".join(p.read_text() for p in out.iterdir())
            self.assertIn("NL · Netherlands", text)
            for field in ("192.0.2.", "utun90", "private-", "secret", "other-session", "2026-01-01",
                          "Est. km", "123.4567", "13.12345", "Vladivostok", "Individual runs"):
                self.assertNotIn(field, text)
            build_site(records[:2], out, "Tokyo")
            self.assertIn("Tokyo", (out / "index.html").read_text())
            self.assertFalse(any(p.name.startswith("followup") for p in out.iterdir()))

    def test_untrusted_labels_and_unexpected_files_are_rejected(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            for key in ("country", "location", "target", "method", "outcome", "tcp_ms"):
                records = fixture()
                obj = records[0] if key in ("country", "location") else records[0]["samples"][0]
                obj[key] = "=PRIVATE()"
                with self.assertRaises(ValueError):
                    build_site(records, out)
            with self.assertRaises(ValueError):
                build_site(fixture()[:1], out)
            with self.assertRaises(ValueError):
                build_site(fixture(), out, "192.0.2.1")
            (out / "raw.json").touch()
            with self.assertRaises(ValueError):
                build_site(fixture(), out)

    def test_single_success_does_not_expose_timing_in_service_csv(self):
        with TemporaryDirectory() as tmp:
            rows = fixture()[:2]
            rows[0]["samples"][0].update(ok=False, outcome="timeout", ttfb_ms=None)
            rows[1]["samples"][0]["ttfb_ms"] = 9999.9
            build_site(rows, Path(tmp))
            self.assertNotIn("9999.9", (Path(tmp) / "pilot-services.csv").read_text())
