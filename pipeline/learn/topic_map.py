"""Step 4b: grow app/public/data/learn/topics.json.

    python -m pipeline.learn.topic_map

Topic: {id, title, field, level, status, origin, tags, added}
  status: queued | written | skipped
  origin: seed | wiki | news | connection

Sources: hand-written seeds, Wikipedia category crawl (2 levels, weekly),
trending concepts found in each day's news (headline phrases + LLM
key_terms, checked against Wikipedia), and lesson connections (add_topics()).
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
MAX_PAGES_PER_ROOT = 300
RECRAWL_DAYS = 7   # weekly: Wikipedia keeps gaining pages in these categories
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
SKIP_TITLE = re.compile(r"^(list|outline|timeline|glossary|index|comparison) of\b|^progress in\b|^(category|template|portal|draft|wikipedia|file|help):", re.I)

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


FILTER_RETRY_WAIT_S = 60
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
        keep = None
        for attempt in range(2):  # Wikidata's query service sometimes refuses right after a big batch
            try:
                keep = set(filter_concepts([t for t, _ in crawled]))
                break
            except requests.RequestException as err:
                log.warning("concept filter failed for %s (%s)%s", cat["title"], type(err).__name__,
                            "; retrying in 60s" if attempt == 0 else "; skipping its pages")
                if attempt == 0:
                    time.sleep(FILTER_RETRY_WAIT_S)
        if keep is None:
            keep, complete = set(), False
        for title, depth in crawled:
            if title in keep:
                out.append({"title": title, "field": cat["field"], "level": "intermediate",
                            "origin": "wiki", "tags": ["niche"] if depth >= 2 else []})
        log.info("%-40s %3d pages, %3d concepts", cat["title"], len(crawled), len(keep))
    return out, complete


# ------------------------------------------------------------------ news terms
# New concepts surface in the news before anyone curates them. Every run,
# phrases from today's headlines (plus LLM key_terms when available) are
# looked up on Wikipedia; real concept pages about our fields become topics.
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-'][A-Za-z0-9]+)*")
PHRASE_STOP = set(
    "a an the of for and or to in on at by with from as is are was were be been its it this that these "
    "how why what when who new says said can will could may might more most than into over after about "
    "first using use uses used based via vs we our your their his her not no now just up out has have had "
    "do does make makes made get gets one two three year years week day today amid could would should".split()
)
MAX_PHRASE_WORDS = 4
MAX_LOOKUPS = 600            # phrases sent to Wikipedia per run (50 per request)
# Concept names are mostly 2-3 words ("flow matching", "surface code");
# 4-word n-grams are usually sentence fragments, so they go last.
LENGTH_PREF = {2: 0, 3: 1, 1: 2, 4: 3}
MAX_EXTRACTS = 60            # pages whose intro is checked for relevance (20 per request)
NEWS_TERMS_PER_RUN = 6       # new trending topics accepted per run
INTRO_CHARS = 600


def _phrases(text: str) -> set[str]:
    """1-4 word n-grams not starting/ending on a stopword. Single words only if acronyms (LLM, VLA)."""
    words = _WORD.findall(text)
    out = set()
    for n in range(1, MAX_PHRASE_WORDS + 1):
        for i in range(len(words) - n + 1):
            g = words[i:i + n]
            if g[0].lower() in PHRASE_STOP or g[-1].lower() in PHRASE_STOP:
                continue
            if n == 1 and not (len(g[0]) >= 3 and g[0].isupper()):
                continue
            out.add(" ".join(g))
    return out


def _variants(phrase: str) -> list[str]:
    """Wikipedia titles are case-sensitive after the first letter: also try sentence case."""
    words = phrase.split()
    sentence = " ".join([words[0][:1].upper() + words[0][1:]] +
                        [w if w.isupper() else w.lower() for w in words[1:]])
    return list(dict.fromkeys([phrase, sentence]))


def _resolve(titles: list[str]) -> dict[str, tuple[str, str]]:
    """lookup title -> (canonical article title, Q-id). Missing and disambiguation pages are dropped."""
    out = {}
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        data = _get(WIKI_API, {"action": "query", "prop": "pageprops", "ppprop": "wikibase_item|disambiguation",
                               "titles": "|".join(chunk), "redirects": 1, "format": "json"})
        q = data.get("query", {})
        hop = {r["from"]: r["to"] for r in q.get("normalized", []) + q.get("redirects", [])}
        pages = {p["title"]: p for p in q.get("pages", {}).values()}
        for t in chunk:
            final = t
            for _ in range(3):  # normalized -> redirect chains are short
                final = hop.get(final, final)
            page = pages.get(final)
            if not page or "missing" in page or page.get("ns", 0) != 0:
                continue
            props = page.get("pageprops", {})
            if "disambiguation" in props or "wikibase_item" not in props:
                continue
            out[t] = (final, props["wikibase_item"])
    return out


def _extracts(titles: list[str]) -> dict[str, str]:
    """Plain-text intros (20 per request -- the API's limit for exintro)."""
    out = {}
    for i in range(0, len(titles), 20):
        chunk = titles[i:i + 20]
        data = _get(WIKI_API, {"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
                               "exlimit": 20, "titles": "|".join(chunk), "redirects": 1, "format": "json"})
        for page in data.get("query", {}).get("pages", {}).values():
            if page.get("extract"):
                out[page["title"]] = page["extract"][:INTRO_CHARS]
    return out


def field_of(intro: str) -> str | None:
    """Field from a page intro, using the news keyword tagger; None = not one of ours."""
    from pipeline.news.fetch import GENERAL_TECH_KEYWORDS, tag_fields
    from pipeline.news.rank import bucket

    fields = tag_fields(intro, [])
    if fields:
        return bucket({"fields": fields})
    # general tech needs two distinct tech words -- one "technology" is not enough
    if len({m.group(0).lower() for m in GENERAL_TECH_KEYWORDS.finditer(intro)}) >= 2:
        return "general-tech"
    return None


def news_term_candidates(doc: dict, news: dict | None = None) -> list[dict]:
    """Trending concepts from today's news that we don't have yet."""
    news = news if news is not None else read_json(NEWS_FILE, default={"items": []})
    known = {norm_key(t["title"]) for t in doc["topics"]}
    score: dict[str, float] = {}
    for it in news.get("items", []):
        boost = 2.0 if it.get("tier") == "top" else 1.0
        phrases = _phrases(it.get("title") or "")
        phrases |= {p for p in _phrases(it.get("summary") or "") if len(p.split()) >= 2}
        for p in phrases:
            score[p] = score.get(p, 0) + boost
        for term in it.get("key_terms") or []:  # LLM-chosen concepts rank first
            score[term] = score.get(term, 0) + 5
    phrases = [p for p in sorted(score, key=lambda p: (-score[p], LENGTH_PREF[len(p.split())], p))
               if norm_key(p) not in known][:MAX_LOOKUPS]
    if not phrases:
        return []

    lookups = list(dict.fromkeys(v for p in phrases for v in _variants(p)))
    resolved = _resolve(lookups)
    pages: dict[str, tuple[str, float]] = {}  # canonical title -> (qid, best score)
    for p in phrases:
        hit = next((resolved[v] for v in _variants(p) if v in resolved), None)
        if hit and norm_key(hit[0]) not in known and not SKIP_TITLE.match(hit[0]):
            title, qid = hit
            pages[title] = (qid, max(score[p], pages.get(title, (qid, 0))[1]))
    if not pages:
        return []

    bad, typed = _classify(sorted({q for q, _ in pages.values()}))
    concepts = sorted((t for t, (q, _) in pages.items() if q in typed and q not in bad),
                      key=lambda t: -pages[t][1])[:MAX_EXTRACTS]
    intros = _extracts(concepts)
    out = []
    for title in concepts:
        field = field_of(intros.get(title, ""))
        if field:
            out.append({"title": title, "field": field, "level": "intermediate",
                        "origin": "news", "tags": ["trending"]})
        if len(out) >= NEWS_TERMS_PER_RUN:
            break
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
    try:
        n_news = add_topics(doc, news_term_candidates(doc))
    except requests.RequestException as err:  # trending terms can wait a day
        log.warning("news term discovery failed (%s); retrying next run", type(err).__name__)
        n_news = 0
    save(doc)
    log.info("topics: +%d seed, +%d wiki, +%d news -> %d total", n_seed, n_wiki, n_news, len(doc["topics"]))
    return doc


if __name__ == "__main__":
    import collections

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    doc = grow()
    print(dict(collections.Counter((t["field"], t["origin"]) for t in doc["topics"])))
