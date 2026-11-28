"""Optional shared LLM client.

The pipeline works without any LLM: with LLM_BACKEND=none (the default) news
uses the sources' own snippets and lessons are built from Wikipedia. An LLM
only adds AI summaries and generated lessons on top.

(GitHub Models, the original plan, was retired on 2026-07-30.)

Env vars:
    LLM_BACKEND   none (default) | openai | ollama
    LLM_BASE_URL  openai backend: any OpenAI-compatible endpoint
    LLM_API_KEY   openai backend: key (store as a GitHub Actions secret, never commit)
    LLM_MODEL     openai backend: model id
    OLLAMA_MODEL  ollama backend: model (default qwen3:8b)
    MAX_REQUESTS  hard cap on HTTP attempts per run (default 40)

Callers check `llm.enabled`, and catch LLMUnavailable to stop cleanly and
publish partial work.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from typing import Any, Callable

import openai
from openai import OpenAI

log = logging.getLogger(__name__)

OLLAMA_BASE_URL = "http://localhost:11434/v1"
DEFAULT_OLLAMA_MODEL = "qwen3:8b"

MAX_TRIES = 4
MAX_RETRY_AFTER = 60  # seconds; longer means a daily limit, so give up


class LLMUnavailable(Exception):
    """Cap reached, rate-limited, or backend unreachable. Stop and keep partial work."""


class LLMJSONError(ValueError):
    """The model did not return parseable JSON, even after one retry."""


_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$")


def _retry_after(err: openai.APIStatusError) -> float | None:
    try:
        value = err.response.headers.get("retry-after")
        return float(value) if value is not None else None
    except (AttributeError, ValueError):
        return None


class LLM:
    def __init__(
        self,
        backend: str | None = None,
        model: str | None = None,
        max_requests: int | None = None,
        client: Any = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.backend = (backend or os.environ.get("LLM_BACKEND") or "none").lower()
        self.max_requests = max_requests or int(os.environ.get("MAX_REQUESTS", "40"))
        self.requests = 0
        self.exhausted = False
        self.model: str | None = None
        self.client: Any = None
        self._sleep = sleep

        if self.backend == "none":
            self.exhausted = True
            log.info("LLM disabled (LLM_BACKEND=none): publishing without AI text")
            return
        if self.backend == "ollama":
            self.model = model or os.environ.get("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL
            self.client = client or OpenAI(base_url=OLLAMA_BASE_URL, api_key="ollama", max_retries=0)
        elif self.backend == "openai":
            self.model = model or os.environ.get("LLM_MODEL")
            base_url = os.environ.get("LLM_BASE_URL")
            api_key = os.environ.get("LLM_API_KEY")
            if client is not None:
                self.client = client
            elif self.model and base_url and api_key:
                self.client = OpenAI(base_url=base_url, api_key=api_key, max_retries=0)
            if self.client is None or not self.model:
                log.error("openai backend needs LLM_BASE_URL, LLM_API_KEY and LLM_MODEL; LLM disabled")
                self.exhausted = True
                return
        else:
            raise ValueError(f"Unknown LLM_BACKEND: {self.backend!r} (use none, openai or ollama)")

        log.info("LLM backend=%s model=%s cap=%d", self.backend, self.model, self.max_requests)

    @property
    def enabled(self) -> bool:
        """False when there is no backend or it has given up for this run."""
        return not self.exhausted

    # ------------------------------------------------------------------ core
    def complete(
        self,
        system: str,
        user: str,
        *,
        json_mode: bool = False,
        temperature: float = 0.3,
        max_tokens: int | None = None,
        extra_messages: list[dict] | None = None,
    ) -> str:
        """Return the model's text reply. Raises LLMUnavailable when we must stop."""
        if self.backend == "ollama":
            system = system + "\n/no_think"
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        messages += extra_messages or []

        kwargs: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": temperature}
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        for attempt in range(1, MAX_TRIES + 1):
            self._take_budget()
            try:
                resp = self.client.chat.completions.create(**kwargs)
                choices = getattr(resp, "choices", None)
                if not choices:
                    # e.g. a non-JSON body, which the SDK hands back as a plain str
                    self._give_up(f"backend returned a non-completion response: {str(resp)[:80]!r}")
                text = choices[0].message.content or ""
                return _THINK_RE.sub("", text).strip()
            except openai.RateLimitError as err:
                wait = _retry_after(err)
                if wait is not None and wait > MAX_RETRY_AFTER:
                    self._give_up(f"rate limited, retry-after {wait:.0f}s")
                self._backoff(attempt, wait, "429")
            except openai.APIStatusError as err:
                if err.status_code < 500:
                    raise  # 4xx other than 429 is a bug in our request; surface it
                self._backoff(attempt, _retry_after(err), str(err.status_code))
            except (openai.APIConnectionError, openai.APITimeoutError) as err:
                self._backoff(attempt, None, type(err).__name__)
        raise AssertionError("unreachable")

    def complete_json(self, system: str, user: str, schema_hint: str) -> Any:
        """Ask for JSON matching schema_hint; retry once on a parse failure."""
        system = (
            f"{system}\n\nRespond with JSON only, no prose and no code fences. "
            f"Use exactly this shape:\n{schema_hint}"
        )
        text = self.complete(system, user, json_mode=True)
        try:
            return _parse_json(text)
        except ValueError:
            log.warning("invalid JSON from model, retrying once")
        retry = [
            {"role": "assistant", "content": text},
            {"role": "user", "content": "That was not valid JSON. Return valid JSON only."},
        ]
        text = self.complete(system, user, json_mode=True, extra_messages=retry)
        try:
            return _parse_json(text)
        except ValueError as err:
            raise LLMJSONError(f"model returned invalid JSON twice: {text[:200]!r}") from err

    # --------------------------------------------------------------- helpers
    def _take_budget(self) -> None:
        if self.exhausted:
            raise LLMUnavailable("LLM disabled for the rest of this run")
        if self.requests >= self.max_requests:
            self._give_up(f"request cap {self.max_requests} reached")
        self.requests += 1

    def _backoff(self, attempt: int, retry_after: float | None, why: str) -> None:
        if attempt >= MAX_TRIES:
            self._give_up(f"{why} after {MAX_TRIES} tries")
        wait = retry_after if retry_after is not None else 2 ** attempt + random.uniform(0, 1)
        log.warning("LLM %s, retry %d/%d in %.1fs", why, attempt, MAX_TRIES - 1, wait)
        self._sleep(wait)

    def _give_up(self, reason: str) -> None:
        self.exhausted = True
        log.error("LLM stopping: %s (used %d requests)", reason, self.requests)
        raise LLMUnavailable(reason)


def _parse_json(text: str) -> Any:
    return json.loads(_FENCE_RE.sub("", text.strip()))


if __name__ == "__main__":
    # Live smoke test: LLM_BACKEND=ollama python -m pipeline.common.llm
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    llm = LLM(max_requests=3)
    if not llm.enabled:
        raise SystemExit("LLM is disabled; set LLM_BACKEND=ollama or openai to test")
    print(llm.complete_json("You are a test.", "Give one fact about qubits.", '{"fact": "string"}'))
    print(f"requests used: {llm.requests}")
