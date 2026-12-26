"""Geographic ordering is a scheduling hint, never a latency score."""

import csv
import json
from math import asin, cos, radians, sin, sqrt
from pathlib import Path


def read_origin(path=None):
    path = path or Path(__file__).resolve().parent.parent / "origin.local.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf8"))
        city, lat, lon = data["city"], float(data["lat"]), float(data["lon"])
        if (not isinstance(city, str) or not city.strip() or
                not -90 <= lat <= 90 or not -180 <= lon <= 180):
            raise ValueError
        return city.strip(), lat, lon
    except (KeyError, ValueError, TypeError, OverflowError):
        raise ValueError("Check city, lat and lon in origin.local.json.") from None


def distance(lat, lon, origin):
    lat0, lon0, lat, lon = map(radians, (*origin[1:], lat, lon))
    a = sin((lat - lat0) / 2) ** 2
    a += cos(lat0) * cos(lat) * sin((lon - lon0) / 2) ** 2
    return round(12742 * asin(sqrt(min(1, a))))


def locations(origin=None):
    with Path(__file__).with_name("locations.csv").open(encoding="utf8") as src:
        rows = list(csv.DictReader(src))
    for row in rows:
        row["km"] = distance(float(row["lat"]), float(row["lon"]), origin) if origin and row["lat"] else None
    if not origin:
        return sorted(rows, key=lambda r: r["location"])
    return sorted(rows, key=lambda r: (r["km"] is None, r["km"]))


if __name__ == "__main__":
    origin = read_origin()
    source = f"From {origin[0]}" if origin else "Set origin.local.json for distances"
    print(f"ID     Location               Reference city        {source}")
    for r in locations(origin):
        km = f"{r['km']:6} km" if r["km"] is not None else " unknown"
        print(f"{r['id']:6} {r['location']:22} {r['reference_city']:21} {km}")
