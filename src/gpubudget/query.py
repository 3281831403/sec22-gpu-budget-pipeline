"""Request validation and result assembly.

A request is exactly three keys: ``gpu`` (one of the hardware tier names),
``min_score`` (a plain ``int`` in ``0..SCORE_MAX``) and ``limit`` (a plain
``int`` in ``1..LIMIT_MAX``).  Bools, strings, extra keys and missing keys are
all refused; a refused request costs nothing and leaves no trace on the state.

Assembly walks only the posting list of the requested tier, keeps records that
can serve it, applies the score floor, orders the result best first with the
batch name as the tie breaker and trims to the limit only after the floor has
been applied -- exactly the ordering of the independent reference reader.

Cost is one unit per valid cache miss, plus one unit per hit emitted.  A
cached answer is charged nothing: no assembly work is done.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = index_mod.SCORE_MAX
LIMIT_MAX = 50

_FIELDS = ("gpu", "min_score", "limit")


def _plain_int(value):
    # bool is a subclass of int but is not a legitimate numeric parameter.
    return isinstance(value, int) and not isinstance(value, bool)


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    if not isinstance(spec["gpu"], str) or spec["gpu"] not in index_mod.LEVEL_BY_NAME:
        return False, "bad_gpu"
    if not _plain_int(spec["min_score"]) or not 0 <= spec["min_score"] <= SCORE_MAX:
        return False, "bad_min_score"
    if not _plain_int(spec["limit"]) or not 1 <= spec["limit"] <= LIMIT_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["batch"],
        "gpu": name,
        "score": score,
        "calls": record["calls"],
    }


def _assemble(index, name, floor, limit, meter):
    level = index_mod.LEVEL_BY_NAME[name]
    rows = []
    # Posting ids are acceptance-order positions into index["records"], so the
    # traversal order is the original line order.  The final sort is stable,
    # which also fixes the tie-break for equal (score, batch) pairs.
    for record_id in index["postings"][name]:
        record = index["records"][record_id]
        if not index_mod.feeds(record, level):
            continue
        score = index_mod.score_of(record, level)
        if score < floor:
            continue
        rows.append((score, record))
    rows.sort(key=lambda pair: (-pair[0], pair[1]["batch"]))
    hits = [_hit(record, name, score) for score, record in rows[:limit]]
    meter.charge(len(hits))
    return hits


def run(index, cache, spec, meter=None):
    """Assemble the hits for a request.

    Returns the hit list, or ``None`` when the request fails validation; the
    caller (pipeline) turns that into a rejected answer without touching any
    state.
    """
    meter = meter if meter is not None else Meter()
    ok, _reason = validate(spec)
    if not ok:
        return None
    hits = cache.get(spec)
    if hits is None:
        meter.charge(1)
        hits = _assemble(index, spec["gpu"], spec["min_score"], spec["limit"], meter)
        cache.put(spec, hits)
    return hits
