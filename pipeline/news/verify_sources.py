"""Fetch every source in sources.yaml and report which ones work.

    python -m pipeline.news.verify_sources

A source passes if it returns HTTP 200, parses, and has at least one entry.
Exit code is 1 if any source fails, so this can gate CI.
"""
from __future__ import annotations

import calendar
import sys
import time
from pathlib import Path

import arxiv
import feedparser
import requests
import yaml

CONFIG = Path(__file__).resolve().parents[1] / "config" / "sources.yaml"
USER_AGENT = "daily-news-feed-reader/0.1"
TIMEOUT = 20


def load_sources(path: Path = CONFIG) -> list[dict]:
    return yaml.safe_load(path.read_text())["sources"]


def _age_hours(struct_time) -> float | None:
    if not struct_time:
        return None
    return (time.time() - calendar.timegm(struct_time)) / 3600


def check_rss(url: str) -> tuple[bool, str]:
    try:
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    except requests.RequestException as err:
        return False, f"request failed: {type(err).__name__}"
    if r.status_code != 200:
        return False, f"HTTP {r.status_code}"
    feed = feedparser.parse(r.content)
    if not feed.entries:
        return False, f"no entries (content-type {r.headers.get('content-type')})"
    ages = [a for a in (_age_hours(e.get("published_parsed") or e.get("updated_parsed")) for e in feed.entries) if a is not None]
    newest = f"newest {min(ages):.0f}h ago" if ages else "no dates"
    return True, f"{len(feed.entries)} entries, {newest}"


def check_arxiv(query: str) -> tuple[bool, str]:
    client = arxiv.Client(page_size=5, delay_seconds=3, num_retries=2)
    search = arxiv.Search(query=query, max_results=5, sort_by=arxiv.SortCriterion.SubmittedDate)
    try:
        results = list(client.results(search))
    except Exception as err:  # arxiv raises several error types
        return False, f"arXiv error: {type(err).__name__}: {err}"
    if not results:
        return False, "no results"
    age = (time.time() - results[0].published.timestamp()) / 3600
    return True, f"{len(results)} results, newest {age:.0f}h ago"


def main() -> int:
    failed = 0
    for src in load_sources():
        ok, detail = check_arxiv(src["url"]) if src["type"] == "arxiv" else check_rss(src["url"])
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {src['name']:<26} {detail}")
    print(f"\n{failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
