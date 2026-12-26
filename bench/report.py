"""Host-side import and static dashboard. No remote scripts or assets."""

import argparse
import csv
import json
import math
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from html import escape
from pathlib import Path
from statistics import median

from .plan import locations, read_origin
from .records import ROOT

SORT_SCRIPT = Path(__file__).with_name("sort.js").read_text(encoding="utf8")
LOCATION_NAMES = {r["id"]: r["location"].replace("USA", "United States") for r in locations()}
COUNTRY_NAMES = {code: name.split(" [")[0] for code, name in LOCATION_NAMES.items() if len(code) == 2}
COUNTRY_NAMES["US"] = "United States"


def label(code, *, exit_country=False):
    names = COUNTRY_NAMES if exit_country else LOCATION_NAMES
    return f"{code} · {names[code]}" if code in names else code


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


def ranking(records):
    groups = defaultdict(list)
    for record in records:
        if "ping" in record:
            groups[record["location"], record["country"]].append(record)
    scores = []
    for (location, country), rounds in groups.items():
        samples = [s for r in rounds for s in r["samples"]]
        times = [s["ttfb_ms"] for s in samples if s["ok"]]
        tcp = [s["tcp_ms"] for s in samples if s["ok"] and s.get("tcp_ms") is not None]
        sent = sum(r["ping"]["sent"] for r in rounds)
        batches = [r["ping"]["rtt_ms"] for r in rounds]
        rtt = sorted(value for batch in batches for value in batch)
        deltas = [abs(a - b) for batch in batches for a, b in zip(batch, batch[1:])]
        scores.append(dict(location=location, country=country, rounds=len(rounds),
                           passed=len(times), total=len(samples), sent=sent, replies=len(rtt),
                           median=median(rtt) if rtt else None,
                           p95=rtt[math.ceil(0.95 * len(rtt)) - 1] if len(rtt) >= 20 else None,
                           variation=median(deltas) if deltas else None,
                           ttfb=median(times) if times else None, tcp=median(tcp) if tcp else None))
    return sorted(scores, key=lambda s: (s["location"] == "DIRECT", -s["passed"] / s["total"],
                                         s["ttfb"] if s["ttfb"] is not None else math.inf))


def table_row(values, numeric):
    cells = []
    for i, value in enumerate(values):
        attr = ""
        if i in numeric:
            key = numeric[i]
            attr = f' data-sort="{key if key is not None else ""}"'
        cells.append(f"<td{attr}>{escape(str(value))}</td>")
    return "<tr>" + "".join(cells) + "</tr>"


def comparison(scores):
    rows = []
    for s in scores:
        icmp = s["replies"] / s["sent"] if s["sent"] else None
        loss = 1 - icmp if icmp is not None else None
        values = (label(s["location"]), label(s["country"], exit_country=True),
                  s["rounds"], f"{s['passed']}/{s['total']}",
                  f"{s['replies']}/{s['sent']}", f"{loss:.1%}" if loss is not None else "—",
                  *("—" if s[key] is None else f"{s[key]:.1f}" for key in ("median", "p95", "variation", "tcp", "ttfb")))
        rows.append(table_row(values, {2: s["rounds"], 3: s["passed"] / s["total"], 4: icmp, 5: loss,
                                       6: s["median"], 7: s["p95"], 8: s["variation"], 9: s["tcp"], 10: s["ttfb"]}))
    if not rows:
        return ""
    return f"""<h2>Location comparison</h2>
<p>Rounds with ICMP measurements only. Default order: HTTP pass rate, then median successful TTFB,
with the direct baseline last. A short run cannot establish long-term stability.</p>
<section><table><thead><tr><th>Location</th><th>Exit</th><th>Rounds</th><th>HTTP</th>
<th>ICMP</th><th>Loss</th><th>RTT ms</th><th>p95 ms</th><th>Δ ms</th><th>TCP ms</th><th>TTFB ms</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table></section>
<p>Median RTT to Cloudflare public DNS and median absolute change between consecutive replies in each round.
Missing ICMP replies can reflect rate limiting. Median TCP connect time and TTFB pool
successful requests across services. Their destinations can differ from the ICMP target.</p>"""


def service_matrix(scores, metrics):
    """Compare exits within one target; exclude partial runs from fastest marks."""
    columns = [(s["location"], s["country"]) for s in scores]
    if not columns:
        return ""
    groups = defaultdict(dict)
    for s in metrics:
        groups[s["target"], s["method"]][s["location"], s["country"]] = s
    labels = [label(location) if location.split("-")[0] == country
              else f"{label(location)} → {label(country, exit_country=True)}"
              for location, country in columns]
    head = "".join(f"<th>{escape(text)}</th>" for text in labels)
    rows = []
    for (target, method), entries in sorted(groups.items()):
        eligible = [s["median"] for key, s in entries.items()
                    if key[0] != "DIRECT" and s["passed"] == s["total"]]
        best = min(eligible, default=None)
        cells = []
        for key in columns:
            s = entries.get(key)
            if not s:
                cells.append('<td data-sort="">—</td>')
            elif s["passed"] < s["total"]:
                cells.append(f'<td data-sort="" class="miss">{s["passed"]}/{s["total"]} · {escape(s["outcomes"])}</td>')
            else:
                winner = key[0] != "DIRECT" and s["median"] == best
                css = "fast" if winner else ""
                cells.append(f'<td data-sort="{s["median"]}" class="{css}">{s["median"]:.0f}</td>')
        rows.append(f"<tr><th>{escape(target)} · {escape(method)}</th>{''.join(cells)}</tr>")
    return f"""<h2>Service comparison</h2>
<p>Median TTFB in milliseconds. Teal marks the fastest VPN with all expected replies for that service.
Amber shows the pass count and observed responses. Small differences may be noise.</p>
<section><table class="matrix"><thead><tr><th>Service</th>{head}</tr></thead>
<tbody>{''.join(rows)}</tbody></table></section>"""


def write_csv(path, rows):
    rows = list(rows)
    with path.open("w", newline="", encoding="utf8") as output:
        if rows:
            writer = csv.DictWriter(output, fieldnames=list(rows[0]))
            writer.writeheader()
            for row in rows:
                writer.writerow({k: round(v, 3) if isinstance(v, float) else v for k, v in row.items()})


def path_note(trace):
    """Summarize responding hops without assigning geography to routers."""
    replies = []
    for line in trace["hops"]:
        match = re.match(r"\s*(\d+)\s+([\d.]+)\s+([\d.]+)\s+ms", line)
        if match:
            replies.append((int(match[1]), match[2], float(match[3])))
    if not replies:
        return "No timed replies"
    state = "Destination replied" if replies[-1][1] == trace["ip"] else "Partial path"
    note = f"{state} · {len(replies)} timed replies"
    if replies[0][0] == 1:
        note += f" · First hop: {replies[0][2]:.1f} ms"
    jumps = [(b[2] - a[2], a[0], b[0]) for a, b in zip(replies, replies[1:])
             if b[0] == a[0] + 1 and b[2] > a[2]]
    if jumps:
        change, a, b = max(jumps)
        note += f" · Largest adjacent RTT rise: {a} → {b} (+{change:.1f} ms)"
    return note


def pilot_rounds(records):
    """Freeze the first completed two-round comparison for each exit country."""
    groups = defaultdict(list)
    for record in sorted(records, key=lambda r: r["started"]):
        if "ping" in record:
            groups[record["location"], record["country"]].append(record)
    return [record for group in groups.values() if len(group) >= 2 for record in group[:2]]


def session_groups(records):
    groups = defaultdict(list)
    for record in records:
        if "session" in record and "ping" in record:
            groups[record["session"], record["location"], record["country"]].append(record)
    for group in groups.values():
        group.sort(key=lambda r: r["started"])
        yield group


def followup_rounds(records):
    """Compare equal-length samples within a single later session per exit."""
    pilot = pilot_rounds(records)
    cutoffs = {(r["location"], r["country"]): r["started"] for r in pilot}
    chosen = {}
    for group in sorted(session_groups(records), key=lambda g: g[0]["started"]):
        first = group[0]
        key = first["location"], first["country"]
        if len(group) >= 8 and key in cutoffs and first["started"] > cutoffs[key]:
            chosen.setdefault(key, group[:8])
    return [record for group in chosen.values() for record in group]


def sessions(records):
    for group in session_groups(records):
        start = datetime.fromisoformat(group[0]["started"])
        last = datetime.fromisoformat(group[-1]["started"])
        score = ranking(group)[0]
        yield dict(start_utc=start.isoformat(timespec="seconds"),
                   span_s=round((last - start).total_seconds()), **score)


def session_table(records):
    rows = []
    for s in sorted(sessions(records), key=lambda row: row["start_utc"], reverse=True):
        minute, second = divmod(s["span_s"], 60)
        values = (s["start_utc"][:19].replace("T", " "), label(s["location"]), label(s["country"], exit_country=True),
                  s["rounds"], f"{minute}:{second:02d}", f"{s['passed']}/{s['total']}",
                  f"{s['replies']}/{s['sent']}",
                  *("—" if s[k] is None else f"{s[k]:.1f}" for k in ("median", "p95", "ttfb")))
        rows.append(table_row(values, {3: s["rounds"], 4: s["span_s"], 5: s["passed"] / s["total"],
                                       6: s["replies"] / s["sent"] if s["sent"] else None,
                                       7: s["median"], 8: s["p95"], 9: s["ttfb"]}))
    if not rows:
        return ""
    return f"""<h2>Individual runs</h2>
<p>Span is the time between the first and last round starts, excluding the final measurement.
Only completed rounds are recorded. The exit is checked at round boundaries.</p>
<section><table class="runs"><thead><tr><th>Start UTC</th><th>Location</th><th>Exit</th>
<th>Rounds</th><th>Span m:ss</th><th>HTTP</th><th>ICMP</th><th>RTT ms</th><th>p95 ms</th><th>TTFB ms</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table></section>"""


def render(records, synthetic=False, pilot=False, followup=False):
    origin = read_origin()
    distances = {r["id"]: r["km"] for r in locations(origin)} if origin else {}
    traces = []
    for item in records:
        for trace in (item.get("ingress"), item.get("trace")):
            if not trace:
                continue
            title = f"{item['started']} · {label(item['location'])} → {trace['host']} ({trace['ip']})"
            text = "\n".join(trace["hops"]) or f"No hops recorded (status: {trace['status']})"
            traces.append(f"<details><summary>{escape(title)}<br>{escape(path_note(trace))}</summary>"
                          f"<pre>{escape(text)}</pre></details>")
    heading = "DEMO · SYNTHETIC DATA" if synthetic else "LOCAL MEASUREMENTS"
    link = ""
    if not synthetic:
        link = '<a href="pilot.html">Two-round pilot</a><a href="followup.html">Eight-round follow-up</a>'
    if pilot:
        heading = "PILOT · FIRST TWO ROUNDS WITH ICMP PER LOCATION AND EXIT COUNTRY"
        link = '<a href="index.html">All measurements</a><a href="followup.html">Eight-round follow-up</a>'
    if followup:
        heading = "FOLLOW-UP · FIRST EIGHT ROUNDS OF ONE POST-PILOT RUN PER LOCATION AND EXIT COUNTRY"
        link = '<a href="index.html">All measurements</a><a href="pilot.html">Two-round pilot</a>'
    paths = ""
    if traces:
        paths = ("<h2>Observed paths</h2><p>One probe per hop. A rise in reply time alone "
                 "cannot locate a bottleneck.</p>" + "".join(traces))
    return page(ranking(records), list(summary(records)), heading, link, len(records),
                city=origin[0] if origin else "", distances=distances, matrix=pilot or followup,
                runs=session_table(records) if not pilot else "", paths=paths)


def page(scores, metrics, heading, link, count, *, city="", distances=None, matrix=True,
         runs="", paths="", intro=""):
    """Render aggregates. Only local reports supply distances, runs and paths."""
    rows = []
    for s in metrics:
        rate = s["passed"] / s["total"]
        values = [label(s["location"]), label(s["country"], exit_country=True)]
        numeric = {}
        if distances:
            km = distances.get(s["location"])
            numeric[2] = km
            values.append(f"{km:,}" if km is not None else "—")
        values.extend([s["target"], s["method"]])
        numeric.update(enumerate((rate, rate, s["median"], s["p95"]), len(values)))
        values.extend([f"{s['passed']} / {s['total']}", f"{rate:.1%}",
                       *("—" if s[key] is None else f"{s[key]:.1f}" for key in ("median", "p95")),
                       s["outcomes"]])
        rows.append(table_row(values, numeric))
    body = "".join(rows) or '<tr><td colspan="10">No rounds collected yet.</td></tr>'
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AmneziaVPN Bench · {heading}</title>
<style>
body{{background:#121922;color:#edf2f7;font:16px/1.6 system-ui;margin:4vw auto;padding:0 3vw;max-width:1540px}}
h1{{font-size:clamp(26px,5vw,46px);margin:4px 0}} b{{color:#7fe5ce;letter-spacing:.13em}}
p,th{{color:#a7bad1}}section{{overflow:auto}}table{{width:100%;border-collapse:collapse;background:#192431}}
td,th{{white-space:nowrap;padding:12px 10px;text-align:right;border-bottom:1px solid #2d4053;font-variant-numeric:tabular-nums}}
th{{font-size:13px}}tr:hover{{background:#243648}}
table:not(.matrix) :is(th,td):nth-child(-n+2),.runs :is(th,td):nth-child(3),.services :is(th,td):nth-child({4 if distances else 3}){{text-align:left}}
thead th:has(button){{padding:0}}
thead button{{padding:13px;width:100%;border:0;background:transparent;color:inherit;font:inherit;text-align:inherit;cursor:pointer}}
thead button::after{{content:"↕";margin-left:.45em;opacity:.6}}
thead button:hover,thead [aria-sort] button{{background:#213c43;color:#7fe5ce}}
thead button:focus-visible{{outline:2px solid #7fe5ce;outline-offset:-3px}}
[aria-sort="ascending"] button::after{{content:"↑";opacity:1}}
[aria-sort="descending"] button::after{{content:"↓";opacity:1}}
.matrix th:first-child{{position:sticky;left:0;text-align:left;background:#192431}}
.matrix td{{text-align:right}}.fast{{color:#7fe5ce;background:#153733;font-weight:700}}
.miss{{color:#ffd096;background:#352c24}}
summary{{padding:12px 0;border-bottom:1px solid #2d4053;cursor:pointer;color:#a7bad1}}
a{{color:#7fe5ce;margin-left:1em}}
</style><main><b>{heading}</b>{link}<h1>AmneziaVPN Bench</h1>
<p>{escape(city) + ' · ' if city else ''}{count} rounds · Grouped by location, exit country and service.</p>
{intro}
<p>Click a column heading to sort. Click again to reverse. Fractions sort by success rate.</p>
{comparison(scores)}{service_matrix(scores, metrics) if matrix else ''}{runs}<h2>Service detail</h2>
<section><table class="services"><thead><tr><th>Location</th><th>Exit</th>{'<th>Est. km</th>' if distances else ''}<th>Service</th><th>Method</th>
<th>Passed</th><th>Rate</th><th>Median ms</th><th>p95 ms</th><th>Outcomes</th></tr></thead>
<tbody>{body}</tbody></table></section>
<p>Time to first byte for expected HTTP responses. p95 requires 20 successes.
An expected 401 confirms connectivity only. Exit country is the IP lookup result.</p>
<section>{paths}</section></main>
<script>{SORT_SCRIPT}</script></html>"""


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
    if not synthetic:
        write_csv(out.with_name("locations.csv"), ranking(records))
        write_csv(out.with_name("services.csv"), summary(records))
        write_csv(out.with_name("sessions.csv"), sessions(records))
        pilot = pilot_rounds(records)
        out.with_name("pilot.html").write_text(render(pilot, pilot=True), encoding="utf8")
        write_csv(out.with_name("pilot.csv"), ranking(pilot))
        write_csv(out.with_name("pilot-services.csv"), summary(pilot))
        followup = followup_rounds(records)
        out.with_name("followup.html").write_text(render(followup, followup=True), encoding="utf8")
        write_csv(out.with_name("followup.csv"), ranking(followup))
        write_csv(out.with_name("followup-services.csv"), summary(followup))
    print(f"{len(records)} rounds · {out.as_uri()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true")
    build(parser.parse_args().demo)
