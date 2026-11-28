"""Step 3b: pull recent items from every source and normalize them.

Fetches up to MAX_AGE_DAYS back so ranking can widen the window on slow
days (weekends, holidays). Ranking prefers the freshest 36h.
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone

from pipeline.common.fetchers import canonical_url, fetch_arxiv, fetch_rss
from pipeline.news.verify_sources import load_sources

log = logging.getLogger(__name__)

MAX_AGE_DAYS = 7

# Keyword -> field tagging, so e.g. a quantum paper in Nature counts as quantum.
FIELD_KEYWORDS = {
    "quantum": r"quantum|qubit|entangle|superconducting circuit|ion trap|photonic|error.correct",
    "robotics": r"robot|humanoid|quadruped|manipulat|locomotion|drone|autonomous vehicle|self.driving|exoskeleton|actuator|gripper",
    "ml": r"machine learning|neural net|deep learning|reinforcement learning|transformer|diffusion model|training data|fine.tun|benchmark|gradient",
    "ai": r"\bai\b|artificial intelligence|language model|\bllm|chatbot|gpt|gemini|claude|agent|multimodal|reasoning model",
}
_FIELD_RES = {f: re.compile(p, re.I) for f, p in FIELD_KEYWORDS.items()}


def tag_fields(text: str, base: list[str]) -> list[str]:
    fields = set(base)
    for field, rx in _FIELD_RES.items():
        if rx.search(text):
            fields.add(field)
    if len(fields) > 1:
        fields.discard("general-tech")
    return sorted(fields)


def normalize(raw: dict, source: dict) -> dict:
    url = canonical_url(raw["url"])
    return {
        "id": hashlib.sha1(url.encode()).hexdigest(),
        "title": raw["title"],
        "url": url if source["type"] == "arxiv" else raw["url"],
        "canonical_url": url,
        "source": source["name"],
        "outlet": source.get("outlet", source["name"]),
        "source_type": source["type"],
        "weight": source["weight"],
        "published": raw["published"].isoformat() if raw["published"] else None,
        "snippet": raw["snippet"],
        "fields": tag_fields(f"{raw['title']} {raw['snippet']}", source["fields"]),
    }


def fetch_all(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=MAX_AGE_DAYS)
    items: list[dict] = []
    for src in load_sources():
        try:
            raw = fetch_arxiv(src["url"]) if src["type"] == "arxiv" else fetch_rss(src["url"])
        except Exception as err:  # one bad source must not sink the run
            log.warning("SKIP %s: %s: %s", src["name"], type(err).__name__, err)
            continue
        fresh = [r for r in raw if r["published"] is None or r["published"] >= cutoff]
        items += [normalize(r, src) for r in fresh]
        log.info("%-26s %3d items (%d within %dd)", src["name"], len(raw), len(fresh), MAX_AGE_DAYS)
    log.info("fetched %d items total", len(items))
    return items


if __name__ == "__main__":
    import collections
    import json

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    items = fetch_all()
    by_field = collections.Counter(f for i in items for f in i["fields"])
    print(json.dumps(dict(by_field), indent=1))
    print(json.dumps(items[:2], indent=1))
