import httpx
import openai
import pytest

from pipeline.common.llm import LLM, LLMJSONError, LLMUnavailable


def _resp(text):
    msg = type("M", (), {"content": text})
    choice = type("C", (), {"message": msg})
    return type("R", (), {"choices": [choice]})


def _status_err(code, retry_after=None):
    headers = {"retry-after": str(retry_after)} if retry_after is not None else {}
    response = httpx.Response(code, headers=headers, request=httpx.Request("POST", "http://x"))
    cls = openai.RateLimitError if code == 429 else openai.InternalServerError
    return cls("err", response=response, body=None)


class FakeClient:
    """Mimics client.chat.completions.create; replays a script of replies/errors."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return _resp(item)


def make(script, **kw):
    sleeps = []
    llm = LLM(backend="openai", model="test-model", client=FakeClient(script), sleep=sleeps.append, **kw)
    return llm, sleeps


def test_complete_returns_text():
    llm, _ = make(["hello"])
    assert llm.complete("sys", "hi") == "hello"
    assert llm.requests == 1


def test_retries_on_429_then_succeeds():
    llm, sleeps = make([_status_err(429), _status_err(503), "ok"])
    assert llm.complete("s", "u") == "ok"
    assert len(sleeps) == 2
    assert llm.requests == 3


def test_uses_short_retry_after_header():
    llm, sleeps = make([_status_err(429, retry_after=7), "ok"])
    llm.complete("s", "u")
    assert sleeps == [7.0]


def test_long_retry_after_gives_up_immediately():
    llm, sleeps = make([_status_err(429, retry_after=3600)])
    with pytest.raises(LLMUnavailable):
        llm.complete("s", "u")
    assert sleeps == []
    assert llm.exhausted


def test_gives_up_after_four_tries_and_stays_disabled():
    llm, _ = make([_status_err(429)] * 4)
    with pytest.raises(LLMUnavailable):
        llm.complete("s", "u")
    assert llm.requests == 4
    with pytest.raises(LLMUnavailable):
        llm.complete("s", "u")
    assert llm.requests == 4  # no further HTTP attempts


def test_request_cap():
    llm, _ = make(["a", "b", "c"], max_requests=2)
    llm.complete("s", "u")
    llm.complete("s", "u")
    with pytest.raises(LLMUnavailable):
        llm.complete("s", "u")
    assert llm.requests == 2


def test_client_4xx_is_not_retried():
    response = httpx.Response(400, request=httpx.Request("POST", "http://x"))
    llm, sleeps = make([openai.BadRequestError("bad", response=response, body=None)])
    with pytest.raises(openai.BadRequestError):
        llm.complete("s", "u")
    assert sleeps == []


def test_default_backend_is_none(monkeypatch):
    monkeypatch.delenv("LLM_BACKEND", raising=False)
    llm = LLM()
    assert llm.backend == "none"
    assert not llm.enabled
    with pytest.raises(LLMUnavailable):
        llm.complete("s", "u")
    assert llm.requests == 0


def test_openai_backend_missing_config_disables(monkeypatch):
    for var in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(var, raising=False)
    llm = LLM(backend="openai")
    assert not llm.enabled
    with pytest.raises(LLMUnavailable):
        llm.complete("s", "u")


def test_non_completion_response_stops_cleanly():
    class StrClient(FakeClient):
        def create(self, **kwargs):
            self.calls.append(kwargs)
            return "OK"  # what the SDK returns for a text/plain body

    llm = LLM(backend="openai", model="m", client=StrClient([]))
    with pytest.raises(LLMUnavailable):
        llm.complete("s", "u")
    assert not llm.enabled


def test_unknown_backend_raises():
    with pytest.raises(ValueError):
        LLM(backend="github")


def test_complete_json_parses_and_strips_fences():
    llm, _ = make(['```json\n{"a": 1}\n```'])
    assert llm.complete_json("s", "u", '{"a": int}') == {"a": 1}
    assert llm.client.calls[0]["response_format"] == {"type": "json_object"}


def test_complete_json_retries_once_on_bad_json():
    llm, _ = make(["not json", '{"ok": true}'])
    assert llm.complete_json("s", "u", "{}") == {"ok": True}
    retry_msgs = llm.client.calls[1]["messages"]
    assert "valid JSON only" in retry_msgs[-1]["content"]


def test_complete_json_fails_after_second_bad_reply():
    llm, _ = make(["nope", "still nope"])
    with pytest.raises(LLMJSONError):
        llm.complete_json("s", "u", "{}")


def test_ollama_disables_thinking_and_strips_think_tags():
    client = FakeClient(["<think>hmm</think>answer"])
    llm = LLM(backend="ollama", client=client)
    assert llm.model == "qwen3:8b"
    assert llm.complete("sys", "u") == "answer"
    assert client.calls[0]["messages"][0]["content"].endswith("/no_think")
