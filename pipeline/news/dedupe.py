"""Step 3c: merge exact duplicates, then group near-duplicate stories.

Output items gain:
    coverage         number of distinct outlets that ran the story (>= 1)
    also_covered_by  [{source, url}] for the other items in the group
"""
from __future__ import annotations

import re

from datasketch import MinHash, MinHashLSH

THRESHOLD = 0.6
NUM_PERM = 128

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOP = set(
    "a an and are as at be by for from has have how in into is it its new of on or our "
    "that the their this to we with what why will can study paper show shows using via".split()
)


def _tokens(item: dict) -> set[str]:
    words = _WORD_RE.findall(f"{item['title']} {item['snippet']}".lower())
    return {w for w in words if w not in _STOP and len(w) > 1}


def _minhash(tokens: set[str]) -> MinHash:
    m = MinHash(num_perm=NUM_PERM)
    for t in tokens:
        m.update(t.encode())
    return m


def _best_key(item: dict):
    # higher weight first, then newest, then longer snippet
    return (item["weight"], item["published"] or "", len(item["snippet"]))


def merge_exact(items: list[dict]) -> list[dict]:
    """Same canonical URL (e.g. arXiv cross-lists): one item, union of fields."""
    by_url: dict[str, dict] = {}
    for it in items:
        key = it["canonical_url"]
        if key not in by_url:
            by_url[key] = dict(it)
            continue
        kept = by_url[key]
        kept["fields"] = sorted(set(kept["fields"]) | set(it["fields"]))
        if _best_key(it) > _best_key(kept):
            it = dict(it, fields=kept["fields"])
            by_url[key] = it
    return list(by_url.values())


def group_near_duplicates(items: list[dict], threshold: float = THRESHOLD) -> list[list[dict]]:
    lsh = MinHashLSH(threshold=threshold, num_perm=NUM_PERM)
    hashes = []
    for i, it in enumerate(items):
        mh = _minhash(_tokens(it))
        hashes.append(mh)
        lsh.insert(str(i), mh)

    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, mh in enumerate(hashes):
        for j in map(int, lsh.query(mh)):
            # LSH is approximate; confirm with the estimated Jaccard
            if j != i and mh.jaccard(hashes[j]) >= threshold:
                parent[find(i)] = find(j)

    groups: dict[int, list[dict]] = {}
    for i, it in enumerate(items):
        groups.setdefault(find(i), []).append(it)
    return list(groups.values())


def dedupe(items: list[dict], threshold: float = THRESHOLD) -> list[dict]:
    out = []
    for group in group_near_duplicates(merge_exact(items), threshold):
        group.sort(key=_best_key, reverse=True)
        best = dict(group[0])
        best["fields"] = sorted({f for it in group for f in it["fields"]})
        best["also_covered_by"] = [{"source": it["source"], "url": it["url"]} for it in group[1:]]
        best["coverage"] = len({it["outlet"] for it in group})
        out.append(best)
    return out


if __name__ == "__main__":
    import logging

    from pipeline.news.fetch import fetch_all

    logging.basicConfig(level=logging.WARNING)
    items = fetch_all()
    deduped = dedupe(items)
    print(f"{len(items)} items -> {len(deduped)} after dedupe")
    for it in sorted(deduped, key=lambda x: -len(x["also_covered_by"])):
        if not it["also_covered_by"]:
            break
        print(f"\n[coverage {it['coverage']}] {it['source']}: {it['title']}")
        for o in it["also_covered_by"]:
            print(f"    + {o['source']}: {o['url']}")
