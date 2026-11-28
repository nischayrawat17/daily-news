"""Step 3d: score stories, pick ~40 with a soft field split, mark top/more tiers.

Score = source weight + recency + coverage boost + intersection boost.

Selection:
  1. Drop junk (journal columns, corrections) and off-topic science.
  2. Each bucket gets a soft target from FIELD_SHARE. It fills from the
     freshest window first (36h), widening to 72h then 7d only if short.
     Fluff (press releases, opinion, explainers) never fills a target.
  3. Slots a bucket couldn't fill go to the best remaining non-fluff items
     from any bucket, so the total stays at TOTAL when real content exists.
     Fluff is used only as a last resort.
  4. arXiv is capped at ARXIV_MAX_SHARE of the final list.
  5. Top tier = the TOP_N highest scores, arXiv only if covered elsewhere,
     per-bucket caps following FIELD_SHARE, at most TOP_PER_OUTLET per outlet.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone

TOTAL = 40
FIELD_SHARE = {"robotics": 0.35, "ai-ml": 0.35, "quantum": 0.15, "general-tech": 0.15}
WINDOWS_H = (36, 72, 168)
ARXIV_MAX_SHARE = 0.5
TOP_N = 10
TOP_PER_OUTLET = 3
TOP_MIN_TITLE_WORDS = 4  # "Farewell" alone tells the reader nothing
# per-bucket top caps follow the split: robotics 4, ai-ml 4, quantum 2, general 2
TOP_PER_BUCKET = {b: max(2, math.ceil(TOP_N * s)) for b, s in FIELD_SHARE.items()}
UNKNOWN_AGE_H = 48

RECENCY_MAX = 2.0
RECENCY_HALF_LIFE_H = 24
COVERAGE_BOOST = 2.0  # per extra outlet
INTERSECTION_BOOST = 1.5
NO_SNIPPET_PENALTY = 0.5
FLUFF_PENALTY = 2.0

# Low-news-value patterns: press releases, opinion/humor, explainers, roundups.
FLUFF = re.compile(
    r"\b(receives?|awarded|wins?) \$?[\d,.]+[kmb]?\b.*\bgrant|\bgrant\b|\bholds? (a )?(forum|summit|event|webinar)|"
    r"\bselected (to|for)\b|\bpartners? with\b|\bpartnership\b|\bappoints?\b|\bjoins\b.*\bboard\b|"
    r"\bguest post\b|\bopinion\b|\bpoetry\b|\bpodcast\b|\bvideo friday\b|\b101\b|\bwebinar\b|"
    r"\bsponsored\b|\bpress release\b|\bfunding round\b|\braises \$|"
    r"\bepisode \d+|^the download\b|\bnominations?\b|\bis now open\b|^how [\w.]+ uses\b|"
    r"\bcelebrat\w+|\banniversary\b",
    re.I,
)

JUNK_TITLE = re.compile(
    r"^(in (science|other) journals|editors'? choice|books in brief|daily briefing|"
    r"(author |publisher )?correction|retraction|expression of concern|erratum|"
    r"news at a glance|research highlights?|this week in)\b",
    re.I,
)
# Shopping/deals content is advertising, not news: excluded entirely.
DEALS = re.compile(
    r"\b(deals?|black friday|cyber monday|prime day|gift guide|gifts? for|coupons?|promo codes?|"
    r"\d+ ?% off|save \$\d+|on sale|discount)\b",
    re.I,
)
HN_POINTS_PER_BONUS = 300  # +1 per 300 HN points
HN_POINTS_MAX_BONUS = 2.0
_INTERSECTIONS = [
    (re.compile(r"robot|humanoid|manipulat|locomotion|drone", re.I),
     re.compile(r"learn|neural|policy|foundation model|language model|\bllm|\bvla\b|transformer|diffusion", re.I)),
    (re.compile(r"quantum|qubit", re.I),
     re.compile(r"machine learning|neural|\bai\b|learning|optimi[sz]", re.I)),
]


def bucket(item: dict) -> str:
    """One bucket per item. Scarcer/priority fields win for multi-field items."""
    f = set(item["fields"])
    if "robotics" in f:
        return "robotics"
    if "quantum" in f:
        return "quantum"
    if f & {"ai", "ml"}:
        return "ai-ml"
    return "general-tech"


def age_hours(item: dict, now: datetime) -> float:
    if not item.get("published"):
        return UNKNOWN_AGE_H
    return max(0.0, (now - datetime.fromisoformat(item["published"])).total_seconds() / 3600)


def is_intersection(item: dict) -> bool:
    f = set(item["fields"])
    if ("robotics" in f or "quantum" in f) and f & {"ai", "ml"}:
        return True
    text = f"{item['title']} {item['snippet']}"
    return any(a.search(text) and b.search(text) for a, b in _INTERSECTIONS)


def score(item: dict, now: datetime) -> float:
    s = float(item["weight"])
    s += RECENCY_MAX * 0.5 ** (age_hours(item, now) / RECENCY_HALF_LIFE_H)
    s += COVERAGE_BOOST * (item.get("coverage", 1) - 1)
    if item.get("points"):
        s += min(HN_POINTS_MAX_BONUS, item["points"] / HN_POINTS_PER_BONUS)
    if is_intersection(item):
        s += INTERSECTION_BOOST
    if not item["snippet"]:
        s -= NO_SNIPPET_PENALTY
    if FLUFF.search(item["title"]):
        s -= FLUFF_PENALTY
    return round(s, 3)


def eligible(item: dict) -> bool:
    return (
        item.get("on_topic", True)
        and not JUNK_TITLE.match(item["title"])
        and not DEALS.search(item["title"])
    )


def rank(items: list[dict], now: datetime | None = None, total: int = TOTAL) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    pool = []
    for it in items:
        if not eligible(it):
            continue
        it = dict(it, score=score(it, now), bucket=bucket(it), intersection=is_intersection(it))
        it["_age"] = age_hours(it, now)
        it["_fluff"] = bool(FLUFF.search(it["title"]))
        pool.append(it)
    pool.sort(key=lambda x: x["score"], reverse=True)

    arxiv_cap = math.floor(total * ARXIV_MAX_SHARE)
    chosen: list[dict] = []
    taken: set[str] = set()
    n_arxiv = 0

    def take(it: dict) -> bool:
        nonlocal n_arxiv
        if it["id"] in taken or len(chosen) >= total:
            return False
        if it["source_type"] == "arxiv":
            if n_arxiv >= arxiv_cap:
                return False
            n_arxiv += 1
        chosen.append(it)
        taken.add(it["id"])
        return True

    # 2. soft per-bucket targets, freshest window first
    for b, share in FIELD_SHARE.items():
        target = round(total * share)
        got = 0
        for window in WINDOWS_H:
            for it in pool:
                if got >= target:
                    break
                if it["bucket"] == b and not it["_fluff"] and it["_age"] <= window and take(it):
                    got += 1

    # 3. redistribute unfilled slots: real items first (freshest window first),
    #    fluff only as a last resort
    for allow_fluff in (False, True):
        for window in WINDOWS_H:
            for it in pool:
                if len(chosen) >= total:
                    break
                if it["_age"] <= window and (allow_fluff or not it["_fluff"]):
                    take(it)

    # 5. tiers
    chosen.sort(key=lambda x: x["score"], reverse=True)
    per_bucket: dict[str, int] = {}
    per_outlet: dict[str, int] = {}
    n_top = 0
    for it in chosen:
        outlet = it.get("outlet", it["source"])
        top_ok = (
            (it["source_type"] != "arxiv" or it.get("coverage", 1) > 1)
            and not it["_fluff"]
            and len(it["title"].split()) >= TOP_MIN_TITLE_WORDS
            and n_top < TOP_N
            and per_bucket.get(it["bucket"], 0) < TOP_PER_BUCKET[it["bucket"]]
            and per_outlet.get(outlet, 0) < TOP_PER_OUTLET
        )
        if top_ok:
            it["tier"] = "top"
            per_bucket[it["bucket"]] = per_bucket.get(it["bucket"], 0) + 1
            per_outlet[outlet] = per_outlet.get(outlet, 0) + 1
            n_top += 1
        else:
            it["tier"] = "more"
        del it["_age"], it["_fluff"]
    chosen.sort(key=lambda x: (x["tier"] != "top", -x["score"]))
    return chosen


if __name__ == "__main__":
    import collections
    import logging

    from pipeline.news.dedupe import dedupe
    from pipeline.news.fetch import fetch_all

    logging.basicConfig(level=logging.WARNING)
    items = dedupe(fetch_all())
    ranked = rank(items)
    print(f"{len(items)} deduped -> {len(ranked)} ranked")
    print("buckets:", dict(collections.Counter(i["bucket"] for i in ranked)))
    print("arxiv:", sum(i["source_type"] == "arxiv" for i in ranked))
    for it in ranked:
        print(f"{it['tier']:<4} {it['score']:5.2f} {it['bucket']:<12} {it['source']:<22} {it['title'][:70]}")
