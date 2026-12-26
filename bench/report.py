"""Host-side import and static dashboard. No remote scripts or assets."""

import argparse
import json
import math
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from html import escape
from statistics import median

from .plan import locations
from .records import ROOT


def load(db, inbox):
    db.execute("CREATE TABLE IF NOT EXISTS rounds (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
    with db:
        for path in sorted(inbox.glob("*.json")):
            if not re.fullmatch(r"[a-f0-9]{32}", path.stem):
                continue
            raw = path.read_text(encoding="utf8")
            item = json.loads(raw)
            if item.get("version") != 1 or not item.get("samples"):
                raise ValueError(f"Unsupported measurement: {path.name}")
            db.execute("INSERT OR IGNORE INTO rounds VALUES (?, ?)", (path.stem, raw))
    return [json.loads(row[0]) for row in db.execute("SELECT payload FROM rounds")]


def summary(records):
    groups = defaultdict(list)
    for item in records:
        for sample in item["samples"]:
            key = (item["location"], item["country"], sample["target"], sample.get("method", "HEAD"))
            groups[key].append(sample)
    for (location, country, target, method), samples in sorted(groups.items()):
        times = sorted(s["ttfb_ms"] for s in samples if s["ok"])
        yield {
            "location": location, "country": country, "target": target, "method": method,
            "total": len(samples), "passed": len(times),
            "median": median(times) if times else None,
            "p95": times[math.ceil(0.95 * len(times)) - 1] if len(times) >= 20 else None,
            "outcomes": ", ".join(sorted({s["outcome"] for s in samples})),
        }


def demo():
    for location, base in (("KR", 170), ("JP", 215)):
        for index in range(24):
            samples = []
            for target in ("Docker Registry", "YouTube", "GitHub"):
                ok = target != "GitHub" or index != 9
                samples.append(dict(target=target, ok=ok, outcome="200" if ok else "timeout",
                                    ttfb_ms=base + index * 2 if ok else None))
            yield dict(location=location, country=location, samples=samples)


def render(records, synthetic=False):
    distances = {r["id"]: r["km"] for r in locations()}
    traces = []
    for item in records:
        if "trace" in item:
            trace = item["trace"]
            title = f"{item['started']} · {item['location']} → {trace['host']} ({trace['ip']})"
            text = "\n".join(trace["hops"]) or f"No hops recorded (status: {trace['status']})"
            traces.append(f"<details><summary>{escape(title)}</summary><pre>{escape(text)}</pre></details>")
    rows = []
    for s in summary(records):
        km = distances.get(s["location"])
        rate = s["passed"] / s["total"]
        values = (s["location"], s["country"], f"{km:,}" if km else "—", s["target"], s["method"],
                  f"{s['passed']} / {s['total']}", f"{rate:.1%}",
                  *("—" if s[key] is None else f"{s[key]:.1f}" for key in ("median", "p95")),
                  s["outcomes"])
        cells = "".join(f"<td>{escape(str(value))}</td>" for value in values)
        rows.append(f"<tr>{cells}</tr>")
    label = "DEMO · SYNTHETIC DATA" if synthetic else "LOCAL MEASUREMENTS"
    body = "".join(rows) or '<tr><td colspan="10">No rounds collected yet.</td></tr>'
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AmneziaVPN Bench · {label}</title>
<style>
body{{background:#121922;color:#edf2f7;font:16px/1.6 system-ui;margin:5vw auto;padding:0 4vw;max-width:1180px}}
h1{{font-size:clamp(26px,5vw,46px);margin:4px 0}} b{{color:#7fe5ce;letter-spacing:.13em}}
p,th{{color:#a7bad1}}section{{overflow:auto}}table{{width:100%;border-collapse:collapse;background:#192431}}
td,th{{white-space:nowrap;padding:13px;text-align:right;border-bottom:1px solid #2d4053;font-variant-numeric:tabular-nums}}
th{{font-size:13px}}td:first-child,td:nth-child(4){{text-align:left}}tr:hover{{background:#243648}}
</style><main><b>{label}</b><h1>AmneziaVPN Bench</h1>
<p>Vladivostok · {len(records)} rounds · All collected sessions grouped by location, exit country and service.</p>
<section><table><thead><tr><th>Location</th><th>Exit</th><th>Est. km</th><th>Service</th><th>Method</th>
<th>Passed</th><th>Rate</th><th>Median ms</th><th>p95 ms</th><th>Outcomes</th></tr></thead>
<tbody>{body}</tbody></table></section>
<p>Time to first byte for expected HTTP responses. p95 requires 20 successes.
An expected 401 confirms connectivity only. Exit country is the IP lookup result.</p>
<section>{''.join(traces)}</section></main></html>"""


def build(synthetic=False):
    if synthetic:
        records = list(demo())
    else:
        data = ROOT / "data"
        data.mkdir(mode=0o700, exist_ok=True)
        with closing(sqlite3.connect(data / "bench.sqlite")) as db:
            records = load(db, data / "inbox")
    out = ROOT / "reports" / ("demo.html" if synthetic else "index.html")
    out.parent.mkdir(mode=0o700, exist_ok=True)
    out.write_text(render(records, synthetic), encoding="utf8")
    print(f"{len(records)} rounds · {out.as_uri()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true")
    build(parser.parse_args().demo)
