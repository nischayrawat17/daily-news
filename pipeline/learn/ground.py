"""Step 5a: gather the only material a lesson may use.

    python -m pipeline.learn.ground "Kalman filter"

For a topic: the Wikipedia lead + key sections (CC BY-SA, trimmed), one
Wikimedia Commons figure with a free licence and attribution, up to 3 arXiv
papers (surveys first) and the page's outgoing links. Everything a lesson
cites must be in `allowed_sources`. A topic with no Wikipedia page and fewer
than 2 papers is not groundable (returns None).
"""
from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timezone
from html.parser import HTMLParser

import arxiv

from pipeline.common.fetchers import canonical_url, clean_text
from pipeline.learn.topic_map import WIKI_API, _get

log = logging.getLogger(__name__)

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
WIKI_LICENSE = {"name": "CC BY-SA 4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/"}
LEAD_CHARS = 1200
DEEPER_CHARS = 2500          # spec: summary + first ~3 sections, ~2,500 chars
DEEPER_SECTIONS = 3
EXTRA_CHARS = 900            # each of History / Applications, when the page has them
MAX_LINKS = 1500
MAX_PAPERS = 3
MIN_PAPERS_WITHOUT_WIKI = 2
FIGURE_WIDTH = 800

SKIP_SECTIONS = re.compile(r"^(see also|references|external links|further reading|notes|bibliography|"
                           r"citations|sources|footnotes|works cited|literature)\b", re.I)
HISTORY_SECTION = re.compile(r"^(history|background|origins?|development|early work)\b", re.I)
APPLICATIONS_SECTION = re.compile(r"^(applications?|uses?|usage|in practice|examples?|use cases)\b", re.I)
FREE_LICENSE = re.compile(r"^(cc0|cc[ -]by(-sa)?( \d\.\d+)?|public domain|pd\b|attribution)", re.I)

# arXiv categories per field, so "Transformer" finds deep-learning papers
ARXIV_CATS = {
    "ai-ml": ["cs.LG", "cs.AI", "cs.CL", "cs.CV", "stat.ML", "cs.NE"],
    "robotics": ["cs.RO", "eess.SY", "cs.SY", "cs.CV", "cs.LG"],
    "quantum": ["quant-ph"],
    "general-tech": [],
}
_arxiv = arxiv.Client(page_size=10, delay_seconds=3, num_retries=3)


# ------------------------------------------------------------------ text
# Wikipedia's HTML extract carries formulas as MathML, which Safari renders
# natively. Output is Markdown text with only allow-listed MathML inline --
# every other tag is dropped and text is escaped, so no page HTML gets through.
MATHML_TAGS = {"math", "mrow", "mi", "mn", "mo", "ms", "mtext", "mspace", "msup", "msub", "msubsup",
               "mfrac", "msqrt", "mroot", "mstyle", "mtable", "mtr", "mtd", "mover", "munder",
               "munderover", "mpadded", "mphantom", "menclose", "semantics", "mmultiscripts",
               "mprescripts", "none"}
MATHML_ATTRS = {"display", "mathvariant", "displaystyle", "scriptlevel", "stretchy", "fence", "separator",
                "lspace", "rspace", "columnalign", "linethickness", "accent", "accentunder", "notation",
                "symmetric", "largeop", "movablelimits", "minsize", "maxsize", "width"}
_SAFE_VALUE = re.compile(r"^[\w.%\- ]{0,40}$")


class _ExtractToMarkdown(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.math = 0      # depth inside <math>
        self.skip = 0      # depth inside <annotation> (TeX source duplicates) / <style>

    def handle_starttag(self, tag, attrs):
        if tag in ("annotation", "annotation-xml", "style", "script"):
            self.skip += 1
        elif self.skip:
            return
        elif tag == "math" or (self.math and tag in MATHML_TAGS):
            self.math += tag == "math"
            keep = "".join(f' {k}="{v}"' for k, v in attrs
                           if k in MATHML_ATTRS and v is not None and _SAFE_VALUE.match(v))
            self.out.append(f"<{tag}{keep}>")
        elif self.math:
            return
        elif tag in ("h2", "h3", "h4"):
            self.out.append("\n" + "=" * int(tag[1]) + " ")
        elif tag in ("p", "div", "dl", "ul", "ol", "table"):
            self.out.append("\n\n")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in ("dd", "br", "tr"):
            self.out.append("\n")
        elif tag in ("b", "strong"):
            self.out.append("**")
        elif tag in ("i", "em"):
            self.out.append("*")

    def handle_endtag(self, tag):
        if tag in ("annotation", "annotation-xml", "style", "script"):
            self.skip = max(0, self.skip - 1)
        elif self.skip:
            return
        elif self.math and tag in MATHML_TAGS:
            self.out.append(f"</{tag}>")
            self.math -= tag == "math"
        elif self.math:
            return
        elif tag in ("h2", "h3", "h4"):
            self.out.append(" " + "=" * int(tag[1]) + "\n")
        elif tag in ("b", "strong"):
            self.out.append("**")
        elif tag in ("i", "em"):
            self.out.append("*")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False) if self.math else
                            html.escape(data, quote=False).replace("\n", " "))


def html_to_markdown(fragment: str) -> str:
    p = _ExtractToMarkdown()
    p.feed(fragment)
    p.close()
    return "".join(p.out)


def visible(text: str) -> str:
    """Text a reader sees (MathML tags removed)."""
    return re.sub(r"<[^>]+>", "", text)


def _tidy(text: str) -> str:
    text = re.sub(r"\(\s*[;,]?\s*\)", "", text)            # "( )" left by stripped pronunciations
    text = re.sub(r"\*\*\s*\*\*|(?<!\*)\*\s*\*(?!\*)", "", text)  # empty emphasis
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _trim(text: str, limit: int) -> str:
    """Cut at a sentence end so the visible text fits limit; never inside <math>."""
    if len(visible(text)) <= limit:
        return text
    best = None
    for m in re.finditer(r"[.!?](?=\s|$)", text):
        head = text[:m.end()]
        if head.count("<math") != head.count("</math>"):
            continue
        if len(visible(head)) > limit:
            break
        best = head
    if best:
        return best.strip()
    # no sentence end fits: cut plain text (math dropped) on a word boundary
    return clean_text(visible(text), limit)


def split_sections(extract: str) -> tuple[str, list[dict]]:
    """Markdown with '== H ==' markers -> (lead, [{title, text}]). Subsections fold into parents."""
    parts = re.split(r"^(={2,})\s*(.+?)\s*\1\s*$", extract, flags=re.M)
    for k in range(2, len(parts), 3):  # parts = [lead, marker, title, body, marker, title, body, ...]
        parts[k] = html.unescape(visible(parts[k]).replace("*", "")).strip()  # plain heading text
    lead, sections = parts[0], []
    for k in range(1, len(parts), 3):
        level, title, body = len(parts[k]), parts[k + 1], parts[k + 2]
        if level == 2 or not sections:
            sections.append({"title": title, "text": body})
        else:
            sections[-1]["text"] += f"\n\n{title}. {body.strip()}" if body.strip() else ""
    return _tidy(lead), [{"title": s["title"], "text": _tidy(s["text"])} for s in sections if _tidy(s["text"])]


# ------------------------------------------------------------------ wikipedia
def fetch_wikipedia(title: str) -> dict | None:
    data = _get(WIKI_API, {"action": "query", "prop": "extracts|pageimages|info|pageprops",
                           "piprop": "name", "inprop": "url", "ppprop": "disambiguation", "titles": title,
                           "redirects": 1, "format": "json"})
    page = next(iter(data.get("query", {}).get("pages", {}).values()), None)
    if not page or "missing" in page or "disambiguation" in page.get("pageprops", {}) or not page.get("extract"):
        return None
    lead, sections = split_sections(html_to_markdown(page["extract"]))
    content = [s for s in sections if not SKIP_SECTIONS.match(s["title"])]

    # History / Applications get their own slots, so "deeper" is the core explanation
    core = [s for s in content if not (HISTORY_SECTION.match(s["title"]) or APPLICATIONS_SECTION.match(s["title"]))]
    per = DEEPER_CHARS // DEEPER_SECTIONS
    deeper = [{"title": s["title"], "text": _trim(s["text"], per)} for s in core[:DEEPER_SECTIONS]]

    def extra(rx):
        s = next((s for s in content if rx.match(s["title"])), None)
        return {"title": s["title"], "text": _trim(s["text"], EXTRA_CHARS)} if s else None

    return {
        "title": page["title"],
        "url": page.get("fullurl") or f"https://en.wikipedia.org/wiki/{page['title'].replace(' ', '_')}",
        "revision": page.get("lastrevid"),
        "lead": _trim(lead, LEAD_CHARS),
        "sections": deeper,
        "history": extra(HISTORY_SECTION),
        "applications": extra(APPLICATIONS_SECTION),
        "image": page.get("pageimage"),
        "license": WIKI_LICENSE,
    }


def fetch_links(title: str) -> list[str]:
    """Article titles the page links to (for real, tappable connections)."""
    links, cont = [], {}
    while len(links) < MAX_LINKS:
        data = _get(WIKI_API, {"action": "query", "prop": "links", "plnamespace": 0, "pllimit": "max",
                               "titles": title, "redirects": 1, "format": "json", **cont})
        for page in data.get("query", {}).get("pages", {}).values():
            links += [l["title"] for l in page.get("links", [])]
        if "continue" not in data:
            break
        cont = data["continue"]
    return links[:MAX_LINKS]


def _strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def fetch_figure(file_name: str | None) -> dict | None:
    """Commons image info -- only freely licensed files hosted on Commons, with attribution."""
    if not file_name:
        return None
    data = _get(COMMONS_API, {"action": "query", "titles": f"File:{file_name}", "prop": "imageinfo",
                              "iiprop": "url|extmetadata|mime", "iiurlwidth": FIGURE_WIDTH, "format": "json"})
    page = next(iter(data.get("query", {}).get("pages", {}).values()), None)
    if not page or "missing" in page or not page.get("imageinfo"):
        return None  # not on Commons (e.g. a local non-free file)
    info = page["imageinfo"][0]
    meta = {k: v.get("value") for k, v in (info.get("extmetadata") or {}).items()}
    license_name = _strip_html(meta.get("LicenseShortName") or "")
    if not FREE_LICENSE.match(license_name) or meta.get("NonFree", "").lower() == "true":
        log.info("figure %s skipped: licence %r", file_name, license_name)
        return None
    if not (info.get("mime") or "").startswith("image/"):
        return None
    return {
        "file": file_name,
        "src": (info.get("thumburl") or info["url"]).split("?")[0],  # drop utm_* tracking
        "page": info.get("descriptionurl"),
        "description": clean_text(_strip_html(meta.get("ImageDescription") or ""), 300),
        "author": clean_text(_strip_html(meta.get("Artist") or meta.get("Credit") or "Unknown"), 160),
        "license": license_name,
        "license_url": meta.get("LicenseUrl"),
        "mime": info.get("mime"),
    }


# ------------------------------------------------------------------ arxiv
def _core(title: str) -> str:
    """'Transformer (deep learning)' -> 'Transformer'; quotes removed for the query."""
    return re.sub(r"\s*\([^)]*\)", "", title).replace('"', "").strip()


def _arxiv_query(title: str, field: str, survey: bool, where: str = "ti") -> str:
    q = f'{where}:"{_core(title)}"'
    if survey:
        q += " AND (ti:survey OR ti:review OR ti:tutorial OR ti:introduction)"
    cats = ARXIV_CATS.get(field) or []
    if cats:
        q += " AND (" + " OR ".join(f"cat:{c}" for c in cats) + ")"
    return q


def _paper(r) -> dict:
    return {
        "title": clean_text(r.title, 300),
        "url": canonical_url(r.entry_id),
        "summary": clean_text(r.summary, 700),
        "published": r.published.date().isoformat() if r.published else None,
        "authors": [a.name for a in r.authors[:3]] + (["et al."] if len(r.authors) > 3 else []),
    }


def fetch_papers(title: str, field: str, n: int = MAX_PAPERS) -> list[dict]:
    """Surveys first (spec: '<topic> survey'), then most relevant papers.

    The topic must be in the paper's title; the abstract is a last resort.
    """
    papers, seen = [], set()
    for survey, where in ((True, "ti"), (False, "ti"), (False, "abs")):
        if len(papers) >= n:
            break
        search = arxiv.Search(query=_arxiv_query(title, field, survey, where), max_results=n * 2,
                              sort_by=arxiv.SortCriterion.Relevance)
        try:
            for r in _arxiv.results(search):
                p = _paper(r)
                if p["url"] not in seen and len(papers) < n:
                    seen.add(p["url"])
                    papers.append({**p, "kind": "survey" if survey else "paper"})
        except (arxiv.ArxivError, OSError) as err:  # HTTPError / UnexpectedEmptyPage / network
            log.warning("arXiv search failed for %r: %s", title, type(err).__name__)
    return papers


# ------------------------------------------------------------------ entry
def ground(topic: dict) -> dict | None:
    """Everything a lesson on `topic` may say and cite. None = not groundable (skip topic)."""
    wiki = fetch_wikipedia(topic["title"])
    papers = fetch_papers(wiki["title"] if wiki else topic["title"], topic["field"])
    if wiki is None and len(papers) < MIN_PAPERS_WITHOUT_WIKI:
        return None
    figure = fetch_figure(wiki.get("image")) if wiki else None
    links = fetch_links(wiki["title"]) if wiki else []

    allowed = []
    if wiki:
        allowed.append({"kind": "wikipedia", "title": f"Wikipedia: {wiki['title']}", "url": wiki["url"],
                        "license": wiki["license"]["name"]})
    if figure:
        allowed.append({"kind": "figure", "title": f"Wikimedia Commons: {figure['file']}", "url": figure["page"],
                        "license": figure["license"]})
    allowed += [{"kind": p["kind"], "title": p["title"], "url": p["url"]} for p in papers]
    return {
        "topic_id": topic["id"],
        "title": wiki["title"] if wiki else topic["title"],
        "field": topic["field"],
        "wikipedia": wiki,
        "figure": figure,
        "papers": papers,
        "links": links,
        "allowed_sources": allowed,
        "grounded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


if __name__ == "__main__":
    import json
    import sys

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    title = sys.argv[1] if len(sys.argv) > 1 else "Kalman filter"
    field = sys.argv[2] if len(sys.argv) > 2 else "robotics"
    g = ground({"id": "x", "title": title, "field": field})
    if g:
        g["links"] = g["links"][:15] + [f"... {len(g['links'])} total"]
    print(json.dumps(g, ensure_ascii=False, indent=1))
