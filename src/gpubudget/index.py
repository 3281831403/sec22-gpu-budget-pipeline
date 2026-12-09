"""Budget headroom estimates and hardware postings.

Every accepted record is filed under every gpu, so a request can walk a
short list instead of the whole table.  The estimate is meant to be a percentage
of the gpu budget that reaches the output.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the level table is
still moving.

One unit is charged per record and gpu placement.
"""

from __future__ import annotations

import json
import time

from . import Meter

LEVELS = (
    {"name": "igpu", "calls": 150, "ms": 16000, "vram": 1024},
    {"name": "laptop", "calls": 600, "ms": 16000, "vram": 4096},
    {"name": "desktop", "calls": 2400, "ms": 8000, "vram": 12288},
    {"name": "workstation", "calls": 9000, "ms": 4000, "vram": 24576},
)

LEVEL_BY_NAME = {level["name"]: level for level in LEVELS}
LEVEL_NAMES = tuple(level["name"] for level in LEVELS)

SCORE_MAX = 1000

_MAGIC = "GPB1"


def score_of(record, level):
    """Predicted score for one record at one gpu, as a percentage."""
    return round(1800 - record["ms"] / 20, 3)


def feeds(record, level):
    """True when this record can serve the gpu at all."""
    return True


def _structure(records, postings):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every record under every gpu; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {name: [] for name in LEVEL_NAMES}
    for record in records:
        for level in LEVELS:
            meter.charge(1)
            postings[level["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "written_at": round(time.time(), 6),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)
