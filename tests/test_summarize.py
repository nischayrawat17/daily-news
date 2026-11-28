import pytest

from pipeline.common.llm import LLMJSONError, LLMUnavailable
from pipeline.news import summarize as sm


def story(i):
    return {"id": f"s{i}", "title": f"T{i}", "snippet": f"snippet {i}", "url": f"https://x/{i}", "source_type": "arxiv"}


class FakeLLM:
    def __init__(self, replies, enabled=True):
        self.replies = list(replies)
        self.enabled = enabled
        self.calls = 0

    def complete_json(self, system, user, schema):
        self.calls += 1
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            if isinstance(r, LLMUnavailable):
                self.enabled = False
            raise r
        return r


def ai_reply(ids):
    return {"stories": [{"id": i, "summary": f"sum {i}", "why_it_matters": "w", "key_terms": ["a", "b", "c", "d"],
                         "level": "advanced"} for i in ids]}


def test_no_llm_keeps_originals():
    out = sm.summarize([story(1)], FakeLLM([], enabled=False))
    assert out[0]["summary"] == "snippet 1" and out[0]["summary_source"] == "original"


def test_batches_and_applies():
    items = [story(i) for i in range(10)]
    llm = FakeLLM([ai_reply([f"s{i}" for i in range(8)]), ai_reply(["s8", "s9"])])
    out = sm.summarize(items, llm)
    assert llm.calls == 2
    assert all(o["summary_source"] == "ai" for o in out)
    assert out[0]["key_terms"] == ["a", "b", "c"]  # capped at 3
    assert out[0]["level"] == "advanced"


def test_partial_failure_publishes_rest_as_original():
    items = [story(i) for i in range(16)]
    llm = FakeLLM([ai_reply([f"s{i}" for i in range(8)]), LLMUnavailable("cap")])
    out = sm.summarize(items, llm)
    assert [o["summary_source"] for o in out] == ["ai"] * 8 + ["original"] * 8


def test_bad_json_batch_falls_back_and_continues():
    items = [story(i) for i in range(16)]
    llm = FakeLLM([LLMJSONError("bad"), ai_reply([f"s{i}" for i in range(8, 16)])])
    out = sm.summarize(items, llm)
    assert [o["summary_source"] for o in out] == ["original"] * 8 + ["ai"] * 8


def test_missing_story_in_reply_and_bad_level():
    reply = {"stories": [{"id": "s0", "summary": "ok", "level": "expert"}]}
    out = sm.summarize([story(0), story(1)], FakeLLM([reply]))
    assert out[0]["summary_source"] == "ai" and out[0]["level"] is None
    assert out[1]["summary_source"] == "original"
