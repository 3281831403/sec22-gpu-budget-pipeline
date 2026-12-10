"""Budget headroom estimates and hardware tier postings.

Every accepted record is filed only under the tiers it can actually serve, so
a request walks one short posting list instead of the whole record table.  The
estimate is the integer headroom percentage used by the contract reference
(``tools/bench.py::ref_score``), clamped to ``[0, 1000]``.

Serialisation is a compact, deterministic payload: a fixed magic prefix plus
a canonical JSON document of packed record rows and tier postings, deflated
with zlib.  There is no wall-clock reading, no randomness and no host-specific
value, so feeding the same records in the same order always produces the same
bytes, and serialising a deserialised payload reproduces the original bytes.

Cost is one unit per accepted record; filing a record under every tier it can
serve is part of accepting it, not a separately measured step.
"""

from __future__ import annotations

import json
import zlib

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
_MAGIC_BYTES = _MAGIC.encode("ascii")

# Fixed field order for the packed record rows; ``id`` is the record position
# and the posting-list entries index into ``records``.
_RECORD_FIELDS = ("id", "batch", "stage", "calls", "tris", "ms", "vram")


def score_of(record, level):
    """Predicted score for one record at one gpu, as a capped integer."""
    call_head = (level["calls"] - record["calls"]) * 1000 // level["calls"]
    time_head = (level["ms"] - record["ms"]) * 1000 // level["ms"]
    mem_head = (level["vram"] - record["vram"]) * 1000 // level["vram"]
    score = (call_head * 4 + time_head * 4 + mem_head * 2) // 10
    if score < 0:
        return 0
    if score > SCORE_MAX:
        return SCORE_MAX
    return score


def feeds(record, level):
    """True when this record can serve the gpu at all.

    The triangle count is validated and carried on the record but does not
    gate tier placement or the score; the contract reference only weighs draw
    calls, frame time and VRAM.
    """
    return (
        record["calls"] <= level["calls"]
        and record["ms"] <= level["ms"]
        and record["vram"] <= level["vram"]
    )


def _structure(records, postings, indexed):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "indexed": indexed,
    }


def build(records, meter=None):
    """File every record under the gpu tiers it can serve."""
    meter = meter if meter is not None else Meter()
    postings = {name: [] for name in LEVEL_NAMES}
    indexed = 0
    for record in records:
        meter.charge(1)
        for level in LEVELS:
            if feeds(record, level):
                postings[level["name"]].append(record["id"])
                indexed += 1
    return _structure(records, postings, indexed)


def _packed_records(records):
    """One compact list per record; field order fixed by ``_RECORD_FIELDS``."""
    return [[record[field] for field in _RECORD_FIELDS] for record in records]


def _unpacked_records(rows):
    return [dict(zip(_RECORD_FIELDS, row)) for row in rows]


def _encode_payload(index):
    payload = {
        "magic": _MAGIC,
        "postings": {
            name: list(index["postings"].get(name, ())) for name in LEVEL_NAMES
        },
        "records": _packed_records(index["records"]),
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return _MAGIC_BYTES + zlib.compress(raw, 9)


def serialize(index):
    """Write the index out as deterministic compact bytes."""
    return _encode_payload(index)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    data = bytes(data)
    if not data.startswith(_MAGIC_BYTES):
        raise ValueError("unknown index payload")
    payload = json.loads(
        zlib.decompress(data[len(_MAGIC_BYTES):]).decode("utf-8")
    )
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    records = _unpacked_records(payload["records"])
    postings = {
        name: list(payload["postings"].get(name, ())) for name in LEVEL_NAMES
    }
    indexed = sum(len(ids) for ids in postings.values())
    return _structure(records, postings, indexed)
