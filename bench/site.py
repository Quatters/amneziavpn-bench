"""Generate a reviewable, aggregate-only static site. No uploads or Git operations."""

import argparse
import math
import re
import sqlite3
from contextlib import closing

from .guest import TARGETS
from .records import ROOT
from .report import (LOCATION_NAMES, followup_rounds, load, page, pilot_rounds,
                     ranking, summary, write_csv)


FILES = {"index.html", "pilot.csv", "pilot-services.csv",
         "followup.html", "followup.csv", "followup-services.csv", ".nojekyll"}


def check_round(record):
    """Reject unexpected labels and measurements before producing public output."""
    if (record["location"] not in {*LOCATION_NAMES, "DIRECT"}
            or not re.fullmatch("[A-Z]{2}", record["country"])):
        raise ValueError("Unknown location or malformed exit country.")
    expected = {target[0] for target in TARGETS}
    samples = record["samples"]
    if len(samples) != len(expected) or {s["target"] for s in samples} != expected:
        raise ValueError("Expected one sample per public target.")
    ping = record["ping"]
    if type(ping["sent"]) is not int or not 0 < ping["sent"] <= 15 or len(ping["rtt_ms"]) > ping["sent"]:
        raise ValueError("Invalid ICMP counts.")
    times = list(ping["rtt_ms"])
    for sample in samples:
        if (sample.get("method", "HEAD") not in ("GET", "HEAD") or type(sample["ok"]) is not bool
                or not re.fullmatch(r"[1-5][0-9]{2}|dns|timeout|curl:[0-9]{1,3}", sample["outcome"])):
            raise ValueError("Unexpected HTTP sample.")
        if sample["ok"]:
            times.append(sample["ttfb_ms"])
            if "tcp_ms" in sample:
                times.append(sample["tcp_ms"])
    if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in times):
        raise ValueError("Expected finite, nonnegative timings.")


def public_summary(records):
    scores = ranking(records)
    metrics = list(summary(records))
    for row in scores + metrics:
        if row["total"] < 2:
            raise ValueError("Public comparisons require repeated measurements.")
        # Avoid reporting a single successful response as a service median.
        if "target" in row and row["passed"] < 2:
            row["median"] = None
        for key in ("median", "p95", "variation", "ttfb", "tcp"):
            if row.get(key) is not None:
                row[key] = round(row[key], 1)
    return scores, metrics


def build_site(records, out, city=""):
    if city and (len(city) > 60 or not all(c.isalpha() or c in " -'" for c in city)):
        raise ValueError("Use only a broad public city name.")
    for record in records:
        if "ping" in record:
            check_round(record)
    pilot = pilot_rounds(records)
    if not pilot:
        raise ValueError("No location has two completed ICMP rounds yet.")
    followup = followup_rounds(records)
    sections = [("pilot", "index.html", "TWO-ROUND PILOT", pilot, public_summary(pilot))]
    if followup:
        sections.append(("followup", "followup.html", "EIGHT-ROUND FOLLOW-UP", followup, public_summary(followup)))

    out.mkdir(mode=0o700, exist_ok=True)
    if out.is_symlink() or any(p.name not in FILES or p.is_symlink() or not p.is_file() for p in out.iterdir()):
        raise ValueError("Unexpected files in site/. Use a clean output directory.")
    for filename in FILES:
        (out / filename).unlink(missing_ok=True)
    (out / ".nojekyll").touch()
    for name, filename, heading, group, (scores, metrics) in sections:
        nav = "".join(f'<a href="{path}">{title.title()}</a>' for _, path, title, _, _ in sections
                      if path != filename)
        nav += f'<a href="{name}.csv">Locations CSV</a><a href="{name}-services.csv">Services CSV</a>'
        nav += '<a href="https://github.com/Quatters/amneziavpn-bench">Source and methodology</a>'
        intro = """<p>Amnezia Premium · AmneziaWG · IPv4. Each round checks ten public HTTPS endpoints
and sends up to 15 ICMP probes. Location is the client selection; exit is Cloudflare’s country estimate.
Only completed rounds are included. Times are in milliseconds. For web use, compare availability
and time to first byte (TTFB) for the same service. These checks do not test signed-in access,
video playback or image downloads. Results vary by network and time of day.</p>"""
        if name == "pilot":
            intro += "<p>First two completed rounds per location and exit country. US-A and US-B are the two unnamed USA entries in list order.</p>"
        else:
            intro += "<p>First eight rounds of one qualifying later session per location and exit country.</p>"
        html = page(scores, metrics, heading, nav, len(group), city=city, intro=intro)
        (out / filename).write_text(html, encoding="utf8")
        write_csv(out / f"{name}.csv", scores)
        write_csv(out / f"{name}-services.csv", metrics)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", default="", help="Optional broad origin to disclose publicly")
    args = parser.parse_args()
    with closing(sqlite3.connect(":memory:")) as db:
        records = load(db, ROOT / "data/inbox")
    try:
        build_site(records, ROOT / "site", args.city)
    except ValueError as error:
        raise SystemExit(str(error))
    print("Review site/index.html. No files were uploaded.")
