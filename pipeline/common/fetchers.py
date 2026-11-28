"""Network fetchers: RSS, arXiv, article text. (Wikipedia comes in Step 5a.)"""
from __future__ import annotations

import calendar
import html
import logging
import re
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import arxiv
import feedparser
import requests

log = logging.getLogger(__name__)

USER_AGENT = "daily-news-feed-reader/0.1"
TIMEOUT = 20

_TRACKING_PARAMS = re.compile(r"^(utm_|fbclid$|gclid$|mc_|ref$|source$|rss$|cmpid$)", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def http_get(url: str) -> requests.Response:
    return requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)


def canonical_url(url: str) -> str:
    """Normalize a URL so the same article always hashes the same."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING_PARAMS.match(k)])
    path = parts.path.rstrip("/") or "/"
    if host == "arxiv.org":  # abs/2401.01234v2 and pdf/2401.01234 -> abs/2401.01234
        m = re.search(r"(\d{4}\.\d{4,5})", path)
        if m:
            path = f"/abs/{m.group(1)}"
    return urlunsplit(("https", host, path, query, ""))


def clean_text(raw: str | None, limit: int = 400) -> str:
    """Strip HTML and whitespace, trim to `limit` chars on a word boundary."""
    text = _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", raw or ""))).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


# Publisher boilerplate seen in real feeds (checked 2026-11-28).
_SNIPPET_JUNK = [
    re.compile(r"^Nature, Published online: [^;]*; doi:\S+\s*"),           # Nature prefix
    re.compile(r"^Science(?: \w+)*, Volume \d+.*$"),                        # Science eTOC: citation only
    re.compile(r"\s*The post .* (?:first )?appeared (?:first )?on .*$"),    # WordPress footer (Quanta)
    re.compile(r"^Insider Brief\s*(?:PRESS RELEASE\s*[—–-]\s*)?"),         # Quantum Insider
    re.compile(r"^Article URL: .*$"),                                       # hnrss: links/points only
]
_HN_POINTS = re.compile(r"Points: (\d+)")
MIN_SNIPPET_WORDS = 6  # shorter is a category label (e.g. Google Research "Generative AI")


def clean_snippet(raw: str | None, limit: int = 400) -> str:
    """clean_text plus removal of publisher boilerplate. May return ''."""
    text = clean_text(raw, limit=2000)
    for rx in _SNIPPET_JUNK:
        text = rx.sub("", text).strip()
    if len(text.split()) < MIN_SNIPPET_WORDS:
        return ""
    return clean_text(text, limit)


def fetch_rss(url: str) -> list[dict]:
    """Return raw entries as {title, url, published (aware dt|None), snippet}."""
    r = http_get(url)
    r.raise_for_status()
    feed = feedparser.parse(r.content)
    out = []
    for e in feed.entries:
        link = e.get("link")
        title = clean_text(e.get("title"), 300)
        if not link or not title:
            continue
        ts = e.get("published_parsed") or e.get("updated_parsed")
        published = datetime.fromtimestamp(calendar.timegm(ts), timezone.utc) if ts else None
        raw_summary = e.get("summary") or e.get("description") or ""
        points = _HN_POINTS.search(raw_summary)
        out.append({
            "title": title,
            "url": link,
            "published": published,
            "snippet": clean_snippet(raw_summary),
            "points": int(points.group(1)) if points else None,
        })
    return out


_arxiv_client = arxiv.Client(page_size=50, delay_seconds=3, num_retries=3)


def fetch_arxiv(query: str, max_results: int = 50) -> list[dict]:
    search = arxiv.Search(query=query, max_results=max_results, sort_by=arxiv.SortCriterion.SubmittedDate)
    out = []
    for p in _arxiv_client.results(search):
        out.append({
            "title": clean_text(p.title, 300),
            "url": p.entry_id,
            "published": p.published,
            "snippet": clean_text(p.summary),
        })
    return out


_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s?#]+)")


def fetch_crossref_abstract(url: str) -> str:
    """Abstract from Crossref's public metadata API, for links that contain a DOI."""
    m = _DOI_RE.search(url)
    if not m:
        return ""
    try:
        r = http_get(f"https://api.crossref.org/works/{m.group(1)}")
        r.raise_for_status()
        return clean_snippet(r.json()["message"].get("abstract"))
    except Exception as err:
        log.info("crossref lookup failed %s: %s", m.group(1), type(err).__name__)
        return ""


def fetch_page_description(url: str) -> str:
    """The publisher's own teaser (og:/meta description), for items whose feed has none."""
    from trafilatura.metadata import extract_metadata

    try:
        r = http_get(url)
        r.raise_for_status()
        meta = extract_metadata(r.text)
    except Exception as err:  # network, bot walls, parse errors: just go without
        log.info("description fetch failed %s: %s", url, type(err).__name__)
        return ""
    return clean_snippet(meta.description if meta else None)


def fetch_article_text(url: str, limit: int = 1500) -> str | None:
    """Main text for summarizing only. Never store this in published output."""
    import trafilatura  # slow import; only needed when an LLM is enabled

    try:
        r = http_get(url)
        r.raise_for_status()
    except requests.RequestException as err:
        log.info("article fetch failed %s: %s", url, type(err).__name__)
        return None
    text = trafilatura.extract(r.text, include_comments=False, include_tables=False)
    return clean_text(text, limit) if text else None
