"""Step 4b: grow app/public/data/learn/topics.json.

    python -m pipeline.learn.topic_map

Topic: {id, title, field, level, status, origin, tags, added}
  status: queued | written | skipped
  origin: seed | wiki | news | connection

Sources: hand-written seeds, Wikipedia category crawl (2 levels, every
RECRAWL_DAYS), news key_terms, and lesson connections (add_topics()).
Non-concepts (people, companies, software, works...) are filtered with
Wikidata "instance of" lookups -- exact, batched and free.
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import requests

from pipeline.common.storage import read_json, write_json
from pipeline.learn.verify_seeds import load_seeds

log = logging.getLogger(__name__)

TOPICS_FILE = "learn/topics.json"
NEWS_FILE = "news/latest.json"
WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
USER_AGENT = "daily-news-learn/0.1"
TIMEOUT = 30

CRAWL_DEPTH = 2
MAX_PAGES_PER_ROOT = 200
RECRAWL_DAYS = 30
LEVELS = ("intro", "intermediate", "advanced")
FIELDS = ("robotics", "ai-ml", "quantum", "general-tech")

# Subcategories that hold things, not concepts.
SKIP_SUBCAT = re.compile(
    r"people|person|researchers|scientists|engineers|roboticists|companies|organi[sz]ations|"
    r"institutes|laborator|universit|competitions|awards|prizes|conferences|journals|"
    r"publications|books|films|television|video games|fiction|software|libraries|products|"
    r"manufacturers|by country|by year|history of|in popular culture|stubs|lists|"
    r"individual|specific|models of|robots by|startups|museums|events|websites",
    re.I,
)
SKIP_TITLE = re.compile(r"^(list|outline|timeline|glossary|index|comparison) of\b|^(category|template|portal|draft|wikipedia|file|help):", re.I)

# Wikidata classes that are not concepts. Matched through the subclass
# hierarchy (instance of / subclass of*), so "research centre" counts as an
# organization. Avoid broad roots: "work" (Q386724) contains algorithms and
# "product" (Q2424752) contains mechanisms -- both checked 2026-11-28.
NON_CONCEPT_CLASSES = {
    "Q5",         # human
    "Q15632617",  # fictional human
    "Q43229",     # organization (companies, universities, institutes, agencies)
    "Q7397",      # software
    "Q571",       # book
    "Q47461344",  # written work
    "Q7725634",   # literary work
    "Q10929058",  # product model (specific machines/systems)
    "Q68",        # computer (instances = specific machines, e.g. a supercomputer)
    "Q9143",      # programming language
    "Q13479982",  # cryptocurrency
    "Q11424",     # film
    "Q7889",      # video game
    "Q1656682",   # event (competitions, controversies, conferences)
    "Q2221906",   # geographic location
    "Q35127",     # website
    "Q1172284",   # dataset
    "Q618779",    # award
    "Q13406463",  # Wikimedia list article
    "Q4167410",   # Wikimedia disambiguation page
}


# ------------------------------------------------------------------ helpers
_DASHES = re.compile(r"[‐-―−]")  # hyphen/en/em dashes, minus


def _ascii(title: str) -> str:
    t = _DASHES.sub("-", title)
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def norm_key(title: str) -> str:
    """Dedupe key: 'Transformer (deep learning)' == 'transformer'."""
    t = re.sub(r"\s*\([^)]*\)", "", _ascii(title))
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _ascii(title)).strip("-")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


MIN_INTERVAL_S = 1.0   # Wikimedia rate-limit etiquette: ~1 request/second, sequential
MAX_RETRY_WAIT_S = 120
_last_call = 0.0


def _request(method: str, url: str, params: dict) -> dict:
    """Throttled request that honours Retry-After on 429/503 (3 tries)."""
    global _last_call
    for attempt in range(3):
        wait = MIN_INTERVAL_S - (time.monotonic() - _last_call)
        if wait > 0:
            time.sleep(wait)
        kw = {"data": params} if method == "POST" else {"params": params}
        r = requests.request(method, url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT, **kw)
        _last_call = time.monotonic()
        if r.status_code in (429, 503) and attempt < 2:
            retry = min(float(r.headers.get("retry-after") or 30), MAX_RETRY_WAIT_S)
            log.info("rate limited by %s, waiting %.0fs", url.split("/")[2], retry)
            time.sleep(retry)
            continue
        r.raise_for_status()
        return r.json()
    raise AssertionError("unreachable")


def _get(url: str, params: dict) -> dict:
    return _request("GET", url, params)


# ------------------------------------------------------------------ store
def load() -> dict:
    return read_json(TOPICS_FILE, default={"topics": [], "wiki_crawled_at": None})


def save(doc: dict) -> None:
    doc["updated"] = _now()
    write_json(TOPICS_FILE, doc)


def add_topics(doc: dict, candidates: list[dict]) -> int:
    """Add candidates {title, field, level?, origin, tags?}; skip duplicates. Returns # added."""
    existing = {norm_key(t["title"]) for t in doc["topics"]}
    ids = {t["id"] for t in doc["topics"]}
    added = 0
    for c in candidates:
        title = c["title"].strip()
        key = norm_key(title)
        if not key or key in existing or SKIP_TITLE.match(title) or c.get("field") not in FIELDS:
            continue
        tid = slug(title)
        while tid in ids:
            tid += "-x"
        doc["topics"].append({
            "id": tid,
            "title": title,
            "field": c["field"],
            "level": c.get("level") if c.get("level") in LEVELS else "intermediate",
            "status": "queued",
            "origin": c["origin"],
            "tags": list(c.get("tags") or []),
            "added": _now(),
        })
        existing.add(key)
        ids.add(tid)
        added += 1
    return added


# ------------------------------------------------------------------ sources
def seed_candidates() -> list[dict]:
    out = []
    for field, entries in load_seeds()["seeds"].items():
        for entry in entries:
            title, level, *tags = entry
            out.append({"title": title, "field": field, "level": level, "origin": "seed", "tags": tags})
    return out


def _category_members(cat: str) -> tuple[list[str], list[str]]:
    pages, subcats, cont = [], [], {}
    while True:
        data = _get(WIKI_API, {"action": "query", "list": "categorymembers", "cmtitle": cat,
                               "cmtype": "page|subcat", "cmlimit": 500, "format": "json", **cont})
        for m in data["query"]["categorymembers"]:
            (subcats if m["ns"] == 14 else pages).append(m["title"]) if m["ns"] in (0, 14) else None
        if "continue" not in data:
            return pages, subcats
        cont = data["continue"]


class CrawlIncomplete(Exception):
    pass


def crawl_category(root: str, depth: int = CRAWL_DEPTH, cap: int = MAX_PAGES_PER_ROOT) -> list[tuple[str, int]]:
    """Breadth-first: (title, depth) for article pages, root pages first.

    Raises CrawlIncomplete (carrying the partial result) if any request failed.
    """
    seen_cats, out, seen_pages = {root}, [], set()
    frontier = [root]
    failed = 0
    for d in range(depth + 1):
        next_frontier = []
        for cat in frontier:
            if len(out) >= cap:
                break
            try:
                pages, subcats = _category_members(cat)
            except requests.RequestException as err:
                log.warning("category %s: %s", cat, type(err).__name__)
                failed += 1
                continue
            for p in pages:
                if p not in seen_pages and len(out) < cap:
                    seen_pages.add(p)
                    out.append((p, d))
            for s in subcats:
                if s not in seen_cats and not SKIP_SUBCAT.search(s):
                    seen_cats.add(s)
                    next_frontier.append(s)
        frontier = next_frontier
        if len(out) >= cap:
            break
    if failed:
        raise CrawlIncomplete(out)
    return out


def _wikidata_ids(titles: list[str]) -> dict[str, str]:
    """title -> Q-id, via pageprops (50 titles per request)."""
    out = {}
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        data = _get(WIKI_API, {"action": "query", "prop": "pageprops", "ppprop": "wikibase_item",
                               "titles": "|".join(chunk), "redirects": 1, "format": "json"})
        q = data.get("query", {})
        back = {r["to"]: r["from"] for r in q.get("redirects", []) + q.get("normalized", [])}
        for page in q.get("pages", {}).values():
            qid = page.get("pageprops", {}).get("wikibase_item")
            if qid:
                title = page["title"]
                out[back.get(title, title)] = qid
    return out


def _sparql_items(query: str) -> set[str]:
    data = _request("POST", WIKIDATA_SPARQL, {"query": query, "format": "json"})
    return {b["item"]["value"].rsplit("/", 1)[-1] for b in data["results"]["bindings"]}


def _classify(qids: list[str]) -> tuple[set[str], set[str]]:
    """Returns (non_concept_qids, typed_qids). Untyped items can't be verified.

    Concepts are usually Wikidata *classes* (P279 subclass of, no junk P31),
    things are *instances* (P31). Only the P31 chain is checked for junk.
    """
    bad, typed = set(), set()
    classes = " ".join(f"wd:{c}" for c in NON_CONCEPT_CLASSES)
    for i in range(0, len(qids), 50):
        values = " ".join(f"wd:{q}" for q in qids[i:i + 50])
        bad |= _sparql_items(f"SELECT DISTINCT ?item WHERE {{ VALUES ?item {{ {values} }} "
                             f"VALUES ?cls {{ {classes} }} ?item wdt:P31/wdt:P279* ?cls . }}")
        typed |= _sparql_items(f"SELECT DISTINCT ?item WHERE {{ VALUES ?item {{ {values} }} "
                               f"?item wdt:P31|wdt:P279 ?t . }}")
    return bad, typed


def filter_concepts(titles: list[str]) -> list[str]:
    """Keep titles Wikidata types as something other than a person/org/work/etc.

    Titles with no Wikidata type are dropped (real concept pages almost always
    have one). Raises requests.RequestException if Wikipedia/Wikidata can't be
    reached; unverified titles are never let through.
    """
    titles = [t for t in titles if not SKIP_TITLE.match(t)]
    qids = _wikidata_ids(titles)
    bad, typed = _classify(sorted(set(qids.values())))
    return [t for t in titles if qids.get(t) in typed and qids[t] not in bad]


def wiki_candidates() -> tuple[list[dict], bool]:
    """Returns (candidates, complete). complete=False means retry next run."""
    out, complete = [], True
    for cat in load_seeds()["categories"]:
        try:
            crawled = crawl_category(cat["title"])
        except CrawlIncomplete as partial:
            crawled, complete = partial.args[0], False
        try:
            keep = set(filter_concepts([t for t, _ in crawled]))
        except requests.RequestException as err:
            log.warning("concept filter failed for %s (%s); skipping its pages", cat["title"], type(err).__name__)
            keep, complete = set(), False
        for title, depth in crawled:
            if title in keep:
                out.append({"title": title, "field": cat["field"], "level": "intermediate",
                            "origin": "wiki", "tags": ["niche"] if depth >= 2 else []})
        log.info("%-40s %3d pages, %3d concepts", cat["title"], len(crawled), len(keep))
    return out, complete


def news_candidates() -> list[dict]:
    news = read_json(NEWS_FILE, default={"items": []})
    out = []
    for it in news["items"]:
        for term in it.get("key_terms") or []:
            out.append({"title": term, "field": it.get("bucket"), "level": it.get("level"), "origin": "news"})
    return out


# ------------------------------------------------------------------ entry
def grow(crawl: bool | None = None) -> dict:
    doc = load()
    n_seed = add_topics(doc, seed_candidates())
    last = doc.get("wiki_crawled_at")
    due = last is None or datetime.fromisoformat(last) < datetime.now(timezone.utc) - timedelta(days=RECRAWL_DAYS)
    n_wiki = 0
    if crawl if crawl is not None else due:
        candidates, complete = wiki_candidates()
        n_wiki = add_topics(doc, candidates)
        if complete:
            doc["wiki_crawled_at"] = _now()
        else:
            log.warning("wiki crawl incomplete; will retry next run")
    n_news = add_topics(doc, news_candidates())
    save(doc)
    log.info("topics: +%d seed, +%d wiki, +%d news -> %d total", n_seed, n_wiki, n_news, len(doc["topics"]))
    return doc


if __name__ == "__main__":
    import collections

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    doc = grow()
    print(dict(collections.Counter((t["field"], t["origin"]) for t in doc["topics"])))
