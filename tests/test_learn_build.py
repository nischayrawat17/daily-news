import json

import requests

from pipeline.common import storage
from pipeline.learn import build as b
from pipeline.learn.ground import WIKI_LICENSE


class NoLLM:
    enabled = False


def topic(i, field="ai-ml"):
    return {"id": f"t{i}", "title": f"Topic {i}", "field": field, "level": "intro", "status": "queued",
            "origin": "seed", "tags": [], "added": "2026-11-28T00:00:00+00:00"}


def grounding(t):
    url = f"https://en.wikipedia.org/wiki/{t['id']}"
    return {"topic_id": t["id"], "title": t["title"], "field": t["field"], "figure": None, "papers": [],
            "links": ["Topic 9"],
            "wikipedia": {"title": t["title"], "url": url, "revision": 1, "lead": "One. Two. Three.",
                          "sections": [], "history": None, "applications": None, "license": WIKI_LICENSE},
            "allowed_sources": [{"kind": "wikipedia", "title": "W", "url": url}]}


def setup(tmp_path, monkeypatch, topics, ground):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    (tmp_path / "learn").mkdir()
    (tmp_path / "learn/topics.json").write_text(json.dumps({"topics": topics}))
    monkeypatch.setattr(b, "ground", ground)
    monkeypatch.setattr(b, "connection_candidates", lambda lessons, doc: [])


def test_build_writes_lessons_index_and_statuses(tmp_path, monkeypatch):
    topics = [topic(i) for i in range(6)] + [topic(9)]

    def ground(t):
        if t["id"] == "t1":
            return None                      # ungroundable -> skipped
        if t["id"] == "t2":
            raise requests.ConnectionError()  # network -> stays queued
        return grounding(t)

    setup(tmp_path, monkeypatch, topics, ground)
    assert b.build(NoLLM(), n=3, grow=False) == 3
    doc = json.loads((tmp_path / "learn/topics.json").read_text())
    status = {t["id"]: t["status"] for t in doc["topics"]}
    assert status["t0"] == status["t3"] == status["t4"] == "written"
    assert status["t1"] == "skipped" and status["t2"] == "queued" and status["t5"] == "queued"
    index = json.loads((tmp_path / "learn/index.json").read_text())
    assert [e["id"] for e in index["lessons"]] == ["t0", "t3", "t4"] and index["count"] == 3
    lesson = json.loads((tmp_path / "learn/lessons/t0.json").read_text())
    assert lesson["tldr"] == "One. Two." and lesson["connections"] == ["Topic 9"]

    # next run continues where this one stopped and never repeats a lesson
    # (t2's network is still down, so it waits again)
    assert b.build(NoLLM(), n=10, grow=False) == 2
    index = json.loads((tmp_path / "learn/index.json").read_text())
    assert [e["id"] for e in index["lessons"]] == ["t0", "t3", "t4", "t5", "t9"]


def test_build_stops_after_repeated_network_failures(tmp_path, monkeypatch):
    calls = []

    def ground(t):
        calls.append(t["id"])
        raise requests.Timeout()

    setup(tmp_path, monkeypatch, [topic(i) for i in range(10)], ground)
    assert b.build(NoLLM(), n=8, grow=False) == 0
    assert len(calls) == b.MAX_NETWORK_FAILURES


def test_produce_policy(monkeypatch):
    t = topic(0)
    g = grounding(t)
    seq = []

    def fake_write(topic, g, known, llm, feedback=None):
        seq.append(feedback)
        return {**b.extractive(topic, g, known), "mode": "llm", "diagram": "not mermaid", "quiz": []}

    monkeypatch.setattr(b, "write_lesson", fake_write)
    out = b.produce(t, g, {}, object())
    # retried once with feedback, then quiz still invalid -> extractive fallback
    assert len(seq) == 2 and seq[0] is None and "quiz must have 3" in seq[1]
    assert out["mode"] == "extractive"
