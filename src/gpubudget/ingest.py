"""Intake for raw draw batch lines.

A draw batch line has exactly six ``|`` separated segments::

    batch|stage|calls|tris|ms|vram

Anything else is refused: wrong segment count, a batch name that does not
match ``[a-z][a-z0-9_-]{1,15}``, an unknown (case-insensitive, trimmed) stage
spelling, a field that is not a plain decimal integer, or a value outside its
documented range.  Refused lines carry a reason code so the run summary can
account for every line that was handed over; every line is counted exactly
once and a rejected line never becomes a record.

The acceptance rules are deliberately identical to the independent reference
reader used by the measurement script, so the manifest and the reference can
never disagree about which lines exist.

Cost is one abstract unit per raw line touched.  Field validation itself is
not separately metered; filing an accepted record in the tier index is
charged by :mod:`gpubudget.index`.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("gbuffer", "shadow", "post", "ui")

# field name, lowest allowed, highest allowed, must be even
FIELDS = (
    ("calls", 2, 200000, False),
    ("tris", 100, 9000000, False),
    ("ms", 200, 33000, False),
    ("vram", 8, 24576, False),
)

# The reference patterns are part of the contract: the name is matched
# against the untrimmed segment, while stage and numeric fields follow the
# same grammar and bounds as tools/bench.py's parse_reference.
_NAME = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_NUMBER = re.compile(r"-?[0-9]{1,7}\Z")


def clean_kind(kind):
    """Normalise a stage spelling: trim surrounding whitespace and lower-case."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def check_line(line):
    """Return ``(record_without_id, "")`` or ``(None, reason_code)``."""
    if not isinstance(line, str):
        return None, "bad_fields"
    parts = line.strip().split("|")
    if len(parts) != 6:
        return None, "bad_fields"
    name, kind, t1, t2, t3, t4 = parts
    if not _NAME.match(name):
        return None, "bad_name"
    stage = clean_kind(kind)
    if stage not in KINDS:
        return None, "bad_stage"
    payload = {"batch": name, "stage": stage}
    for text, (field, low, high, even) in zip((t1, t2, t3, t4), FIELDS):
        if not _NUMBER.match(text):
            return None, "bad_number"
        value = int(text)
        if even and value % 2:
            return None, "bad_alignment"
        if not low <= value <= high:
            return None, "bad_range"
        payload[field] = value
    return payload, ""


def parse_lines(lines, meter=None):
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the
    number of lines dropped for it; ids are assigned in acceptance order
    starting at 0 and equal each record's position in the returned list.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        payload, code = check_line(line)
        if payload is None:
            _bump(reasons, code)
            continue
        payload["id"] = len(records)
        records.append(payload)
    return records, reasons
