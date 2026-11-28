"""Step 5d: write the next lessons.

    python -m pipeline.learn.build                 # no LLM: extractive lessons
    LLM_BACKEND=ollama python -m pipeline.learn.build

Per run: refresh the topic map (seeds, weekly crawl, trending news terms),
pick LESSONS_PER_RUN topics (field split, foundations first), then
ground -> write -> validate each one, and save
  learn/lessons/<id>.json   the lesson
  learn/index.json          {id, title, field, level, tags, mode, created}
Topics end up "written" or "skipped"; a network failure leaves a topic
queued for the next run.
"""
from __future__ import annotations

import logging
import os

import requests

from pipeline.common.llm import LLM
from pipeline.common.storage import read_json, write_json
from pipeline.learn import topic_map
from pipeline.learn.ground import ground
from pipeline.learn.pick import pick
from pipeline.learn.validate import connection_candidates, drop_diagram, validate
from pipeline.learn.write_lesson import extractive, write_lesson

log = logging.getLogger(__name__)

INDEX_FILE = "learn/index.json"
LESSONS_PER_RUN = int(os.environ.get("LESSONS_PER_RUN", "8"))
MAX_NETWORK_FAILURES = 3   # in a row: Wikipedia/arXiv is down, stop and retry next run
PICK_SLACK = 3             # pick extra topics in case some can't be grounded


def lesson_path(topic_id: str) -> str:
    return f"learn/lessons/{topic_id}.json"


def produce(topic: dict, g: dict, known: dict[str, str], llm: LLM | None) -> dict | None:
    """Spec 5c policy: regenerate once with feedback; then drop the diagram if that's the
    only problem; then fall back to extractive; None if nothing valid (topic skipped)."""
    lesson = write_lesson(topic, g, known, llm)
    errors, diagram_errors = validate(lesson, g["allowed_sources"])
    if (errors or diagram_errors) and lesson["mode"] == "llm":
        log.info("%s failed validation, retrying: %s", topic["id"], "; ".join(errors + diagram_errors))
        lesson = write_lesson(topic, g, known, llm, feedback="; ".join(errors + diagram_errors))
        errors, diagram_errors = validate(lesson, g["allowed_sources"])
    if not errors and diagram_errors:
        log.info("%s: dropping diagram (%s)", topic["id"], diagram_errors[0])
        return drop_diagram(lesson)
    if not errors:
        return lesson
    if lesson["mode"] == "llm":
        log.info("%s: LLM lesson invalid twice (%s); using extractive", topic["id"], errors[0])
        lesson = extractive(topic, g, known)
        errors, _ = validate(lesson, g["allowed_sources"])
        if not errors:
            return lesson
    log.warning("%s: no valid lesson (%s); skipping topic", topic["id"], errors[0])
    return None


def index_entry(lesson: dict) -> dict:
    return {k: lesson[k] for k in ("id", "title", "field", "level", "tags", "mode", "created")}


def build(llm: LLM | None = None, n: int = LESSONS_PER_RUN, grow: bool = True) -> int:
    llm = llm if llm is not None else LLM()
    if grow:
        try:
            topic_map.grow()
        except Exception as err:  # never let topic discovery block today's lessons
            log.warning("topic map refresh failed (%s); using the current map", type(err).__name__)
    doc = topic_map.load()
    by_id = {t["id"]: t for t in doc["topics"]}
    known = {topic_map.norm_key(t["title"]): t["title"] for t in doc["topics"]}
    index = read_json(INDEX_FILE, default={"lessons": []})
    have = {e["id"] for e in index["lessons"]}

    written, failures = [], 0
    for topic in pick(doc["topics"], n * PICK_SLACK):
        if len(written) >= n or failures >= MAX_NETWORK_FAILURES:
            break
        t = by_id[topic["id"]]
        if t["id"] in have:  # lesson already exists (e.g. topics.json restored): don't redo it
            t["status"] = "written"
            continue
        try:
            g = ground(t)
        except requests.RequestException as err:
            failures += 1
            log.warning("%s: grounding failed (%s); stays queued", t["id"], type(err).__name__)
            continue
        failures = 0
        lesson = produce(t, g, known, llm) if g else None
        if lesson is None:
            t["status"] = "skipped"
            t["skip_reason"] = "no grounding" if g is None else "no valid lesson"
            continue
        write_json(lesson_path(t["id"]), lesson)
        index["lessons"].append(index_entry(lesson))
        have.add(t["id"])
        t["status"] = "written"
        written.append(lesson)
        log.info("wrote %-40s %-12s %s", lesson["title"], lesson["field"], lesson["mode"])

    n_conn = topic_map.add_topics(doc, connection_candidates(written, doc)) if written else 0
    topic_map.save(doc)
    index["count"] = len(index["lessons"])
    index["updated"] = topic_map._now()
    write_json(INDEX_FILE, index)
    queued = sum(t["status"] == "queued" for t in doc["topics"])
    log.info("lessons: +%d this run, %d total; +%d topics from connections; %d queued",
             len(written), index["count"], n_conn, queued)
    return len(written)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    build()
