"""Step 3e: AI summaries (optional).

With an LLM: batch BATCH_SIZE stories per request and ask for summary,
why_it_matters, key_terms and level, using only the provided snippet/text.
Without one (or once it gives up): keep the source's own snippet and mark
summary_source "original".
"""
from __future__ import annotations

import json
import logging

from pipeline.common.fetchers import fetch_article_text
from pipeline.common.llm import LLM, LLMJSONError, LLMUnavailable

log = logging.getLogger(__name__)

BATCH_SIZE = 8
LEVELS = {"intro", "intermediate", "advanced"}

SYSTEM = """You write short news briefs for a reader becoming fluent in AI, ML, robotics and quantum computing.
For each story, using ONLY the provided title, snippet and text (never outside knowledge):
- summary: 2 sentences, plain English, in your own words. Never copy sentences from the text.
- why_it_matters: 1 sentence on the significance for the field.
- key_terms: up to 3 technical concepts a learner could study (concepts, not company or people names).
- level: "intro", "intermediate" or "advanced" (how much background the story assumes).
If the text is too thin to say something true, keep the summary short rather than guessing."""

SCHEMA = '{"stories": [{"id": "string", "summary": "string", "why_it_matters": "string", "key_terms": ["string"], "level": "intro|intermediate|advanced"}]}'


def _original(item: dict) -> dict:
    return dict(item, summary=item["snippet"], why_it_matters=None, key_terms=[], level=None,
                summary_source="original")


def _story_payload(item: dict) -> dict:
    text = None
    if item["source_type"] != "arxiv":
        text = fetch_article_text(item["url"])  # used only for this prompt, never stored
    return {"id": item["id"], "title": item["title"], "snippet": item["snippet"], "text": text or ""}


def _apply(item: dict, ai: dict) -> dict:
    summary = (ai.get("summary") or "").strip()
    if not summary:
        return _original(item)
    level = ai.get("level") if ai.get("level") in LEVELS else None
    terms = [t.strip() for t in ai.get("key_terms") or [] if isinstance(t, str) and t.strip()][:3]
    return dict(item, summary=summary, why_it_matters=(ai.get("why_it_matters") or "").strip() or None,
                key_terms=terms, level=level, summary_source="ai")


def summarize(items: list[dict], llm: LLM) -> list[dict]:
    if not llm.enabled:
        return [_original(it) for it in items]

    out: list[dict] = []
    for start in range(0, len(items), BATCH_SIZE):
        batch = items[start:start + BATCH_SIZE]
        if not llm.enabled:
            out += [_original(it) for it in batch]
            continue
        try:
            payload = [_story_payload(it) for it in batch]
            reply = llm.complete_json(SYSTEM, json.dumps({"stories": payload}), SCHEMA)
            by_id = {s.get("id"): s for s in (reply.get("stories") or []) if isinstance(s, dict)}
            out += [_apply(it, by_id[it["id"]]) if it["id"] in by_id else _original(it) for it in batch]
        except LLMUnavailable:
            log.warning("LLM unavailable; remaining %d stories keep original snippets", len(items) - start)
            out += [_original(it) for it in batch]
        except (LLMJSONError, AttributeError, TypeError) as err:
            log.warning("batch %d: bad LLM reply (%s); keeping originals", start // BATCH_SIZE, err)
            out += [_original(it) for it in batch]
    n_ai = sum(it["summary_source"] == "ai" for it in out)
    log.info("summaries: %d ai, %d original", n_ai, len(out) - n_ai)
    return out
