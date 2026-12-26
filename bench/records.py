"""Publish one complete round at a time, even if later rounds are interrupted."""

import json
import os
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent


def publish(folder, record):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / (uuid4().hex + ".json")
    tmp = path.with_suffix(".part")
    with tmp.open("x", encoding="utf8") as out:
        json.dump(record, out, allow_nan=False)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)
    return path
