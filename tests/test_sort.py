"""Offline browser check. Never access a real browser profile or measurement data."""

import os
import subprocess
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from bench.report import demo, render


CHROME = Path(os.getenv("BENCH_CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
CHECK = """
<script>
let checks = 0;
for (const table of document.querySelectorAll("table")) {
  const body = table.tBodies[0];
  const rows = Array.from(body.rows);
  const headers = table.tHead.rows[0].cells;
  for (const header of headers) {
    for (const direction of ["ascending", "descending"]) {
      header.querySelector("button").click();
      if (header.getAttribute("aria-sort") !== direction ||
          table.querySelectorAll("[aria-sort]").length !== 1 ||
          body.rows.length !== rows.length) throw Error("Header state or row count");
      const cells = Array.from(body.rows, row => row.cells[header.cellIndex]);
      for (let i = 1; i < cells.length; i++) {
        const a = cells[i - 1], b = cells[i];
        if (b.dataset.sort === "") continue;
        if (a.dataset.sort === "") throw Error("Missing value above data");
        const diff = a.hasAttribute("data-sort") ? Number(a.dataset.sort) - Number(b.dataset.sort)
          : a.textContent.localeCompare(b.textContent, "en", {numeric: true});
        if (!Number.isFinite(diff) || (direction === "ascending" ? diff > 0 : diff < 0))
          throw Error("Incorrect sort");
      }
      checks++;
    }
  }
}
document.body.textContent = "Checked: " + checks;
</script>
"""


def browser_check(html):
    with TemporaryDirectory() as tmp:
        page = Path(tmp) / "check.html"
        page.write_text(html.replace("</html>", CHECK + "</html>"), encoding="utf8")
        result = subprocess.run([str(CHROME), "--headless", "--disable-gpu", "--no-first-run",
                                 "--disable-background-networking", "--disable-sync",
                                 "--host-resolver-rules=MAP * ~NOTFOUND", f"--user-data-dir={tmp}/profile",
                                 "--dump-dom", page.as_uri()], capture_output=True, text=True, timeout=60, check=True)
        return result.stdout


class SortTests(unittest.TestCase):
    def test_numeric_keys_and_missing_values(self):
        item = dict(next(demo()), ping=dict(sent=10, rtt_ms=[9, 11]))
        html = render([item])
        self.assertIn('data-sort="0.2">2/10', html)
        self.assertIn('data-sort="0.8">80.0%', html)
        self.assertIn('data-sort="">—', html)
        self.assertIn('data-sort="10.0">10.0', html)
        self.assertNotIn("<script src", html)

    @unittest.skipUnless(CHROME.is_file(), "Set BENCH_CHROME to run the offline browser test")
    @patch("bench.report.read_origin", return_value=("Example", 10, 20))
    def test_click_every_header_twice(self, _):
        records = [dict(item, session=item["location"], started=f"2026-01-01T00:{i:02}:00+00:00",
                        ping=dict(sent=1, rtt_ms=[900] if i % 2 else []))
                   for i, item in enumerate(demo())]
        for pilot, count in ((False, 62), (True, 48)):
            dom = browser_check(render(records, pilot=pilot))
            self.assertRegex(dom[-100:], rf"<body>Checked: {count}\s*</body>")
