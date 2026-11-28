"""Step 5b: turn grounding (5a) into a lesson.

Two modes, one lesson shape:
- "extractive" (no LLM): sections are excerpts of the grounded Wikipedia
  article (CC BY-SA, attributed, trimmed); connections are links from that
  article to topics already in the bank; one "What is X?" review card.
- "llm": the spec's full lesson (intuition, Mermaid diagram, researcher
  talk, quiz), written only from the grounding. Falls back to extractive.

Fields the writer can't fill are None / [] and the app hides them.
Figure, further reading and sources always come from the grounding itself.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

from pipeline.common.llm import LLM, LLMJSONError, LLMUnavailable
from pipeline.learn.ground import visible
from pipeline.learn.topic_map import norm_key

log = logging.getLogger(__name__)

MAX_CONNECTIONS = 5
MIN_CONNECTIONS = 3

# ------------------------------------------------------------------ sentences
_ABBREV = re.compile(r"(\b(e\.g|i\.e|etc|vs|al|approx|fig|eq|no|dr|mr|mrs|ms|prof|st|jr|sr|inc|ltd|ca)|\b[A-Z]|"
                     r"\b(?:[A-Z]\.){2,}[A-Z]?)\.$", re.I)


def split_sentences(text: str) -> list[str]:
    """Sentence split that respects abbreviations ('e.g.', 'U.S.', 'R. E. Kalman') and <math>."""
    out, start = [], 0
    for m in re.finditer(r"[.!?](?=\s+[A-Z0-9(\[\"'*<])", text):
        head = text[start:m.end()]
        if text[:m.end()].count("<math") != text[:m.end()].count("</math>"):
            continue
        if _ABBREV.search(head):
            continue
        out.append(head.strip())
        start = m.end()
    rest = text[start:].strip()
    if rest:
        out.append(rest)
    return out


# ------------------------------------------------------------------ shared
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sources(g: dict) -> list[dict]:
    return [{"title": s["title"], "url": s["url"]} for s in g["allowed_sources"]]


def _attribution(g: dict, mode: str) -> dict | None:
    w = g.get("wikipedia")
    if not w:
        return None
    rev = f" (revision {w['revision']})" if w.get("revision") else ""
    how = "Text excerpted and trimmed from" if mode == "extractive" else "Written with reference to"
    return {"text": f'{how} the Wikipedia article "{w["title"]}"{rev}, licensed {w["license"]["name"]}.',
            "url": w["url"], "license": w["license"]["name"], "license_url": w["license"]["url"]}


def connections(g: dict, known: dict[str, str], text: str) -> list[str]:
    """Bank topics this article links to, most central (earliest mentioned) first.

    known: norm_key(title) -> topic title. Only real, tappable topics.
    """
    me = norm_key(g["title"])
    linked = {}
    for link in g.get("links") or []:
        k = norm_key(link)
        if k in known and k != me:
            linked[k] = known[k]
    low = visible(text).lower()

    def pos(k):
        name = short_title(linked[k]).lower()
        names = [name]
        tail = name.split(" ", 1)[-1]
        if " " in name and len(tail) >= 8:  # "Quantum superposition" is mentioned as "superposition"
            names.append(tail)
        hits = [m.start() for n in names if (m := re.search(rf"\b{re.escape(n)}\b", low))]  # "bit" not in "qubit"
        return min(hits) if hits else len(low) + 1

    ranked = sorted(linked, key=pos)
    mentioned = [k for k in ranked if pos(k) <= len(low)]
    chosen = mentioned[:MAX_CONNECTIONS]
    if len(chosen) < MIN_CONNECTIONS:  # top up with other linked bank topics
        chosen += [k for k in ranked if k not in chosen][:MIN_CONNECTIONS - len(chosen)]
    return [linked[k] for k in chosen]


def _base(topic: dict, g: dict, mode: str) -> dict:
    return {
        "id": topic["id"],
        "title": g["title"],
        "field": topic["field"],
        "level": topic.get("level", "intermediate"),
        "tags": topic.get("tags", []),
        "mode": mode,
        "created": _now(),
        "tldr": None, "intuition": None, "diagram": None, "diagram_caption": None,
        "deeper": None, "history": None, "researcher_talk": None, "real_world": None,
        "connections": [], "quiz": [], "cards": [],
        "figure": g.get("figure"),
        "further_reading": g.get("papers") or [],
        "sources": _sources(g),
        "attribution": _attribution(g, mode),
    }


def short_title(title: str) -> str:
    """'Transformer (deep learning)' -> 'Transformer'."""
    return re.sub(r"\s*\([^)]*\)", "", title).strip()


def _cards(lesson: dict) -> list[dict]:
    """FSRS review cards. Without an LLM: one 'What is X?' card backed by the TL;DR."""
    if not lesson.get("tldr"):
        return []
    return [{"front": f"What is {short_title(lesson['title'])}?", "back": lesson["tldr"]}]


# ------------------------------------------------------------------ extractive
def _section_md(s: dict | None) -> str | None:
    return s["text"] if s and s.get("text") else None


def extractive(topic: dict, g: dict, known: dict[str, str]) -> dict:
    lesson = _base(topic, g, "extractive")
    w = g.get("wikipedia")
    if w:
        sentences = split_sentences(w["lead"])
        lesson["tldr"] = " ".join(sentences[:2])
        rest = " ".join(sentences[2:])
        parts = ([rest] if rest else []) + [f"### {s['title']}\n\n{s['text']}" for s in w["sections"]]
        lesson["deeper"] = "\n\n".join(parts) or None
        lesson["history"] = _section_md(w.get("history"))
        lesson["real_world"] = _section_md(w.get("applications"))
        text = "\n".join(filter(None, [w["lead"], lesson["deeper"]]))
    else:  # paper-grounded only: the survey abstracts carry the lesson
        papers = g["papers"]
        lesson["tldr"] = " ".join(split_sentences(papers[0]["summary"])[:2])
        lesson["deeper"] = "\n\n".join(f"### {p['title']}\n\n{p['summary']}" for p in papers)
        text = lesson["deeper"]
    lesson["connections"] = connections(g, known, text)
    lesson["cards"] = _cards(lesson)
    return lesson


# ------------------------------------------------------------------ llm
SYSTEM = """You write one lesson for a curious reader who wants to talk fluently with researchers in AI, ML, robotics and quantum computing.
Rules:
- Use ONLY facts in the provided material. If something isn't there, leave it out. Never invent people, dates, numbers, papers or URLs.
- Your own words; do not copy sentences from the material.
- Math as KaTeX: $...$ inline. Keep it light.
- diagram: valid Mermaid (flowchart TD/LR, sequenceDiagram or graph). Short node labels in double quotes, no parentheses or special characters outside quotes. It must show how the thing works.
- connections: 3-5 Wikipedia article titles of closely related concepts; prefer ones from the "linked topics" list.
- quiz: 3 multiple-choice questions that test understanding, not trivia. 4 choices each, exactly one correct; answer_index is 0-based.
- sources: only URLs from the allowed sources list.
Return JSON only."""

SCHEMA = json.dumps({
    "tldr": "2 sentences",
    "intuition": "analogy-first explanation, ~150 words",
    "deeper": "technical explanation, ~300 words, markdown, $...$ allowed",
    "diagram": "mermaid source", "diagram_caption": "one sentence",
    "history": "origin, key people, landmark papers -- only from the material",
    "researcher_talk": {"terms": [{"term": "string", "definition": "one line"}],
                        "open_questions": ["string", "string"], "conversation_line": "string"},
    "real_world": "where it is used today",
    "connections": ["Wikipedia title"],
    "quiz": [{"question": "string", "choices": ["a", "b", "c", "d"], "answer_index": 0, "explanation": "string"}],
    "sources": [{"title": "string", "url": "string"}],
})


def material(g: dict, known: dict[str, str]) -> str:
    """The grounding as plain text for the prompt (math tags stripped to their text)."""
    out = []
    w = g.get("wikipedia")
    if w:
        out.append(f"# Wikipedia: {w['title']}\n{visible(w['lead'])}")
        for s in w["sections"] + [x for x in (w.get("history"), w.get("applications")) if x]:
            out.append(f"## {s['title']}\n{visible(s['text'])}")
    for p in g.get("papers") or []:
        out.append(f"# Paper ({p.get('published')}): {p['title']}\n{p['summary']}")
    linked = connections(g, known, "\n".join(out))
    out.append("# Linked topics\n" + ", ".join(linked or ["(none)"]))
    out.append("# Allowed sources\n" + "\n".join(f"- {s['title']}: {s['url']}" for s in g["allowed_sources"]))
    return "\n\n".join(out)


def _apply_llm(lesson: dict, ai: dict) -> dict:
    for k in ("tldr", "intuition", "deeper", "diagram", "diagram_caption", "history", "researcher_talk",
              "real_world", "quiz"):
        if ai.get(k):
            lesson[k] = ai[k]
    if ai.get("connections"):
        lesson["connections"] = [str(c) for c in ai["connections"]][:MAX_CONNECTIONS]
    if ai.get("sources"):
        lesson["llm_sources"] = ai["sources"]  # checked against allowed_sources in 5c
    lesson["cards"] = _cards(lesson)
    return lesson


def write_lesson(topic: dict, g: dict, known: dict[str, str], llm: LLM | None = None,
                 feedback: str | None = None) -> dict:
    """LLM lesson when available, else (or on failure) extractive. Raises LLMUnavailable only
    if the caller should stop using the LLM -- the lesson itself is still returned via fallback."""
    fallback = extractive(topic, g, known)
    if not (llm and llm.enabled):
        return fallback
    user = material(g, known) + f"\n\nWrite the lesson on: {g['title']}"
    if feedback:  # 5c retry: tell the model what failed
        user += f"\n\nYour previous attempt failed validation: {feedback}. Fix it."
    try:
        ai = llm.complete_json(SYSTEM, user, SCHEMA)
    except LLMUnavailable:
        log.warning("LLM unavailable; extractive lesson for %s", topic["id"])
        return fallback
    except (LLMJSONError, AttributeError, TypeError) as err:
        log.warning("LLM lesson failed for %s (%s); extractive", topic["id"], type(err).__name__)
        return fallback
    if not isinstance(ai, dict):
        return fallback
    lesson = _base(topic, g, "llm")
    # anything the model left empty keeps the extractive version
    for k in ("tldr", "deeper", "history", "real_world", "connections", "cards"):
        lesson[k] = fallback[k]
    return _apply_llm(lesson, ai)
