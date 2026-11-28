from collections import Counter

from pipeline.learn.pick import pick

_n = 0


def topic(field, level="intermediate", origin="seed", tags=(), status="queued"):
    global _n
    _n += 1
    return {"id": f"t{_n}", "title": f"T{_n}", "field": field, "level": level, "origin": origin,
            "tags": list(tags), "status": status, "added": f"2026-11-28T00:00:{_n:02d}"}


def many(field, k, **kw):
    return [topic(field, **kw) for _ in range(k)]


def test_split_follows_shares():
    topics = many("robotics", 50) + many("ai-ml", 50) + many("quantum", 50) + many("general-tech", 50)
    c = Counter(t["field"] for t in pick(topics, 20))
    assert c == {"robotics": 7, "ai-ml": 7, "quantum": 3, "general-tech": 3}


def test_soft_split_when_field_empty():
    topics = many("robotics", 50) + many("ai-ml", 50)
    out = pick(topics, 10)
    assert len(out) == 10 and Counter(t["field"] for t in out) == {"robotics": 5, "ai-ml": 5}


def test_returns_fewer_only_when_exhausted():
    assert len(pick(many("quantum", 3), 8)) == 3


def test_foundations_and_seeds_first():
    topics = [topic("robotics", "advanced"), topic("robotics", "intro", origin="wiki"),
              topic("robotics", "intro"), topic("robotics", "intermediate")]
    levels = [(t["origin"], t["level"]) for t in pick(topics, 4)]
    assert levels == [("seed", "intro"), ("seed", "intermediate"), ("seed", "advanced"), ("wiki", "intro")]


def test_every_fourth_pick_is_special_when_available():
    topics = many("robotics", 10) + [topic("robotics", "advanced", tags=["history"])]
    out = pick(topics, 4)
    assert out[3]["tags"] == ["history"]


def test_regular_turns_avoid_special_and_keep_file_order():
    topics = [topic("ai-ml", "intro", tags=["history"]), topic("ai-ml", "intro"), topic("ai-ml", "intro"),
              topic("ai-ml", "intro"), topic("ai-ml", "intro")]
    out = pick(topics, 4)
    assert [t["id"] for t in out] == [topics[1]["id"], topics[2]["id"], topics[3]["id"], topics[0]["id"]]


def test_special_turn_prefers_trending():
    topics = many("ai-ml", 5) + [topic("ai-ml", tags=["history"]), topic("ai-ml", origin="news", tags=["trending"])]
    out = pick(topics, 4)
    assert out[3]["tags"] == ["trending"]


def test_skips_non_queued():
    topics = [topic("ai-ml", status="written"), topic("ai-ml", status="skipped"), topic("ai-ml")]
    assert len(pick(topics, 5)) == 1
