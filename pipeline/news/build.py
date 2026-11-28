"""Step 3f: news pipeline entry point.

    python -m pipeline.news.build

fetch -> dedupe -> rank -> fill missing snippets -> summarize -> write
    app/public/data/news/latest.json
    app/public/data/news/archive/YYYY-MM-DD.json   (last ARCHIVE_DAYS kept)
"""
from __future__ import annotations

import collections
import logging
import sys
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pipeline.common.fetchers import fetch_crossref_abstract, fetch_page_description
from pipeline.common.llm import LLM
from pipeline.common.storage import data_path, write_json
from pipeline.news.dedupe import dedupe
from pipeline.news.fetch import fetch_all
from pipeline.news.rank import rank
from pipeline.news.summarize import summarize

log = logging.getLogger(__name__)

ARCHIVE_DAYS = 14
LOCAL_TZ = ZoneInfo("America/New_York")
MIN_ITEMS_TO_PUBLISH = 5  # fewer means the fetch broke; keep the previous latest.json

PUBLIC_FIELDS = (
    "id", "title", "url", "source", "published", "fields", "bucket", "tier", "score",
    "coverage", "intersection", "summary", "why_it_matters", "key_terms", "level",
    "summary_source", "sources", "also_covered_by",
)


def fill_missing_snippets(items: list[dict]) -> None:
    for it in items:
        if not it["snippet"]:
            it["snippet"] = fetch_crossref_abstract(it["url"]) or fetch_page_description(it["url"])


def _display_source(item: dict) -> str:
    """Aggregator items show the site they link to, e.g. 'nytimes.com via HN'."""
    if item.get("outlet") == "Hacker News":
        host = urlsplit(item["url"]).netloc.lower().removeprefix("www.")
        return f"{host} via HN"
    return item["source"]


def to_public(item: dict) -> dict:
    item = dict(item)
    item["source"] = _display_source(item)
    item["kind"] = "paper" if item["source_type"] == "arxiv" else "article"
    item["sources"] = [{"title": item["source"], "url": item["url"]}] + [
        {"title": o["source"], "url": o["url"]} for o in item.get("also_covered_by", [])
    ]
    return {k: item.get(k) for k in PUBLIC_FIELDS} | {"kind": item["kind"]}


def prune_archive(today: date) -> None:
    archive = data_path("news/archive")
    if not archive.exists():
        return
    cutoff = today - timedelta(days=ARCHIVE_DAYS)
    for f in archive.glob("*.json"):
        try:
            if date.fromisoformat(f.stem) < cutoff:
                f.unlink()
                log.info("pruned %s", f.name)
        except ValueError:
            continue


def build(llm: LLM | None = None) -> int:
    now = datetime.now(timezone.utc)
    today = now.astimezone(LOCAL_TZ).date()
    llm = llm or LLM()

    ranked = rank(dedupe(fetch_all(now)), now=now)
    if len(ranked) < MIN_ITEMS_TO_PUBLISH:
        log.error("only %d items ranked; not overwriting latest.json", len(ranked))
        return 1

    fill_missing_snippets(ranked)
    items = [to_public(it) for it in summarize(ranked, llm)]

    doc = {
        "generated_at": now.isoformat(timespec="seconds"),
        "date": today.isoformat(),
        "llm": llm.backend if llm.requests else "none",
        "counts": dict(collections.Counter(it["bucket"] for it in items)),
        "items": items,
    }
    write_json("news/latest.json", doc)
    write_json(f"news/archive/{today.isoformat()}.json", doc)
    prune_archive(today)
    log.info("wrote %d items (%d top) for %s", len(items), sum(i["tier"] == "top" for i in items), today)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("arxiv").setLevel(logging.WARNING)
    sys.exit(build())
