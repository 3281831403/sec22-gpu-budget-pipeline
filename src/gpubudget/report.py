"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: counters plus the busiest stages.  It carries no wall-clock reading and
no other run-dependent value, so two runs over the same batch render to
exactly the same text and the rendered JSON parses back to the report itself.
"""

from __future__ import annotations

import json


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]

    per_stage = {}
    for record in state["records"]:
        name = record["stage"]
        per_stage[name] = per_stage.get(name, 0) + 1
    busiest = sorted(per_stage.items(), key=lambda pair: (-pair[1], pair[0]))[:3]

    cache_stats = state["cache"].stats()
    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))
    return {
        "batches": accepted,
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + rejected,
        "indexed": int(state["index"].get("indexed", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_stages": [[name, count] for name, count in busiest],
        "version": "1",
    }


def render(report):
    """Render a summary as deterministic text."""
    return json.dumps(report, indent=1, sort_keys=True)
