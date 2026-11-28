"""Step 5c: check a lesson before it ships.

validate() returns (errors, diagram_errors). Policy (spec 5c, used by build):
regenerate once with the errors as feedback; if it still fails, drop just
the diagram when that's the only problem, otherwise ship the extractive
lesson; if even that fails, the topic is skipped.

Mermaid is checked with mermaid-cli (`mmdc`) when installed (CI installs
it); without it the diagram ships unchecked -- the app renders diagrams in
try/catch, so a bad one only shows "diagram unavailable".
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import requests

from pipeline.learn import topic_map
from pipeline.learn.ground import MATHML_TAGS

log = logging.getLogger(__name__)

TEXT_FIELDS = ("tldr", "intuition", "deeper", "history", "real_world", "diagram_caption")
REQUIRED_TEXT = ("tldr", "deeper")
MERMAID_START = re.compile(r"^\s*(flowchart|graph|sequenceDiagram|stateDiagram(-v2)?|classDiagram|mindmap|timeline)\b")
URL_RE = re.compile(r"https?://[^\s)\]>\"']+")
TAG_RE = re.compile(r"</?([a-zA-Z][\w-]*)")
QUIZ_LEN = 3
MMDC_TIMEOUT_S = 60
REPO = Path(__file__).resolve().parents[2]


def _mmdc() -> str | None:
    for cand in (os.environ.get("MMDC"), REPO / "app" / "node_modules" / ".bin" / "mmdc", shutil.which("mmdc")):
        if cand and Path(cand).exists():
            return str(cand)
    return None


def check_mermaid(src: str) -> str | None:
    """None if OK (or no checker installed), else the error."""
    if not MERMAID_START.match(src or ""):
        return "diagram does not start with a Mermaid diagram type"
    mmdc = _mmdc()
    if not mmdc:
        return None
    with tempfile.TemporaryDirectory() as d:
        inp, out = Path(d, "d.mmd"), Path(d, "d.svg")
        inp.write_text(src, encoding="utf-8")
        try:
            cmd = [mmdc, "-i", str(inp), "-o", str(out), "-q"]
            if os.environ.get("MMDC_PUPPETEER_CONFIG"):  # CI: Chromium needs --no-sandbox
                cmd += ["-p", os.environ["MMDC_PUPPETEER_CONFIG"]]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=MMDC_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return "mermaid-cli timed out"
        if r.returncode != 0 or not out.exists():
            msg = (r.stderr or r.stdout).strip().splitlines()
            return "invalid Mermaid: " + (next((l for l in msg if "Error" in l or "Parse" in l), msg[0] if msg else "?"))[:200]
    return None


def _is_text(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


def validate(lesson: dict, allowed_sources: list[dict]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    allowed = {s["url"] for s in allowed_sources}

    for k in REQUIRED_TEXT:
        if not _is_text(lesson.get(k)):
            errors.append(f"{k} is empty")
    for k in TEXT_FIELDS:
        v = lesson.get(k)
        if v is not None and not isinstance(v, str):
            errors.append(f"{k} must be a string")

    # sources: always from grounding; the model's own list must be a subset
    if not lesson.get("sources"):
        errors.append("no sources")
    for s in (lesson.get("sources") or []) + (lesson.get("llm_sources") or []):
        url = s.get("url") if isinstance(s, dict) else None
        if url not in allowed:
            errors.append(f"source not in allowed_sources: {url}")

    # no URL anywhere in the text unless it was fetched
    for k in TEXT_FIELDS:
        for url in URL_RE.findall(lesson.get(k) or "") if isinstance(lesson.get(k), str) else []:
            if url.rstrip(".,;") not in allowed:
                errors.append(f"{k} mentions an unfetched URL: {url}")

    # markup: Markdown plus allow-listed MathML only
    for k in TEXT_FIELDS:
        v = lesson.get(k)
        if isinstance(v, str):
            bad = {t.lower() for t in TAG_RE.findall(v)} - MATHML_TAGS
            if bad:
                errors.append(f"{k} contains HTML tags: {sorted(bad)}")

    quiz = lesson.get("quiz") or []
    if lesson.get("mode") == "llm" and len(quiz) != QUIZ_LEN:
        errors.append(f"quiz must have {QUIZ_LEN} questions, has {len(quiz)}")
    for i, q in enumerate(quiz):
        ch = q.get("choices") if isinstance(q, dict) else None
        if not (isinstance(q, dict) and _is_text(q.get("question")) and isinstance(ch, list)
                and 2 <= len(ch) <= 6 and all(_is_text(c) for c in ch) and len(set(ch)) == len(ch)
                and isinstance(q.get("answer_index"), int) and 0 <= q["answer_index"] < len(ch)
                and _is_text(q.get("explanation"))):
            errors.append(f"quiz[{i}] malformed")

    rt = lesson.get("researcher_talk")
    if rt is not None and not (isinstance(rt, dict) and isinstance(rt.get("terms"), list)
                               and all(isinstance(t, dict) and _is_text(t.get("term")) and _is_text(t.get("definition"))
                                       for t in rt["terms"])):
        errors.append("researcher_talk malformed")

    conns = lesson.get("connections")
    if not isinstance(conns, list) or not all(_is_text(c) for c in conns):
        errors.append("connections must be a list of titles")

    diagram_errors = []
    if lesson.get("diagram"):
        err = check_mermaid(lesson["diagram"]) if isinstance(lesson["diagram"], str) else "diagram must be a string"
        if err:
            diagram_errors.append(err)
    return errors, diagram_errors


def drop_diagram(lesson: dict) -> dict:
    lesson["diagram"] = lesson["diagram_caption"] = None
    return lesson


def connection_candidates(lessons: list[dict], doc: dict) -> list[dict]:
    """Connections not yet in the bank, verified as Wikipedia concept pages (spec 5c -> 4b)."""
    known = {topic_map.norm_key(t["title"]) for t in doc["topics"]}
    wanted: dict[str, str] = {}
    for L in lessons:
        for c in L.get("connections") or []:
            if topic_map.norm_key(c) not in known:
                wanted.setdefault(c, L["field"])
    if not wanted:
        return []
    try:
        resolved = topic_map._resolve(list(wanted))
        bad, typed = topic_map._classify(sorted({q for _, q in resolved.values()}))
    except requests.RequestException as err:
        log.warning("connection check failed (%s); will retry when they come up again", type(err).__name__)
        return []
    return [{"title": title, "field": wanted[c], "level": "intermediate", "origin": "connection"}
            for c, (title, q) in resolved.items() if q in typed and q not in bad]
