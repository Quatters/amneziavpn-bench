"""Geographic ordering is a scheduling hint, never a latency score."""

import csv
from math import asin, cos, radians, sin, sqrt
from pathlib import Path


def distance(lat, lon):
    lat0, lon0, lat, lon = map(radians, (43.115, 131.886, lat, lon))
    a = sin((lat - lat0) / 2) ** 2
    a += cos(lat0) * cos(lat) * sin((lon - lon0) / 2) ** 2
    return round(12742 * asin(sqrt(min(1, a))))


def locations():
    with Path(__file__).with_name("locations.csv").open(encoding="utf8") as src:
        rows = list(csv.DictReader(src))
    for row in rows:
        row["km"] = distance(float(row["lat"]), float(row["lon"])) if row["lat"] else None
    return sorted(rows, key=lambda r: (r["km"] is None, r["km"]))


if __name__ == "__main__":
    print("ID     Location               Reference city        From Vladivostok")
    for r in locations():
        km = f"{r['km']:6} km" if r["km"] is not None else " unknown"
        print(f"{r['id']:6} {r['location']:22} {r['reference_city']:21} {km}")
