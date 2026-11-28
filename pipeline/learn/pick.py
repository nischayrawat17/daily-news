"""Step 4c: choose the next N queued topics to write.

- Fields rotate by smooth weighted round-robin over FIELD_SHARE (robotics +
  AI/ML first). Soft: a field with nothing queued gives its turn away.
- Within a field: curated topics (seed/news/connection) before the Wikipedia
  long tail, and foundations first (intro -> intermediate -> advanced).
- Every SPECIAL_EVERY-th pick is a special topic when one is available:
  trending (from the news) first, then intersection / niche / history.
"""
from __future__ import annotations

FIELD_SHARE = {"robotics": 0.35, "ai-ml": 0.35, "quantum": 0.15, "general-tech": 0.15}
SPECIAL_EVERY = 4
SPECIAL_TAGS = {"trending", "intersection", "niche", "history"}  # trending = found in today's news
LEVEL_RANK = {"intro": 0, "intermediate": 1, "advanced": 2}
ORIGIN_RANK = {"seed": 0, "connection": 0, "news": 0, "wiki": 1}


def _order_key(t: dict):
    # sorted() is stable: ties keep topics.json order, i.e. the seed file's teaching order
    return (ORIGIN_RANK.get(t["origin"], 1), LEVEL_RANK.get(t["level"], 1))


def _is_special(t: dict) -> bool:
    return bool(SPECIAL_TAGS & set(t.get("tags") or []))


def pick(topics: list[dict], n: int) -> list[dict]:
    queues = {f: sorted((t for t in topics if t["status"] == "queued" and t["field"] == f), key=_order_key)
              for f in FIELD_SHARE}
    credit = {f: 0.0 for f in FIELD_SHARE}
    chosen: list[dict] = []
    while len(chosen) < n:
        live = [f for f in FIELD_SHARE if queues[f]]
        if not live:
            break
        total = sum(FIELD_SHARE[f] for f in live)
        for f in live:
            credit[f] += FIELD_SHARE[f] / total
        field = max(live, key=lambda f: credit[f])
        credit[field] -= 1
        q = queues[field]
        want_special = (len(chosen) + 1) % SPECIAL_EVERY == 0
        # special turns take a trending topic first, then any special; regular turns the first regular one
        idx = next((i for i, t in enumerate(q) if want_special and "trending" in (t.get("tags") or [])),
                   next((i for i, t in enumerate(q) if _is_special(t) == want_special), 0))
        chosen.append(q.pop(idx))
    return chosen


if __name__ == "__main__":
    import sys

    from pipeline.learn.topic_map import load

    n = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    for t in pick(load()["topics"], n):
        print(f"{t['field']:<12} {t['level']:<12} {t['origin']:<5} {','.join(t['tags']):<14} {t['title']}")
