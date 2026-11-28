from datetime import datetime, timedelta, timezone

from pipeline.news.rank import bucket, rank

NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
_n = 0


def item(fields, source_type="rss", weight=3, age_h=1, title=None, coverage=1, on_topic=True):
    global _n
    _n += 1
    return {
        "id": f"id{_n}", "title": title or f"Test story number {_n}", "snippet": "a real snippet of text here",
        "fields": fields, "source": "arXiv" if source_type == "arxiv" else "Src", "source_type": source_type,
        "weight": weight, "coverage": coverage, "on_topic": on_topic,
        "published": (NOW - timedelta(hours=age_h)).isoformat(),
    }


def test_bucket_priority():
    assert bucket({"fields": ["ai", "robotics"]}) == "robotics"
    assert bucket({"fields": ["ml", "quantum"]}) == "quantum"
    assert bucket({"fields": ["ml"]}) == "ai-ml"
    assert bucket({"fields": ["general-tech"]}) == "general-tech"


def test_junk_and_off_topic_dropped():
    out = rank([item(["general-tech"], title="In Other Journals"),
                item(["general-tech"], on_topic=False),
                item(["ai"])], now=NOW)
    assert len(out) == 1


def test_soft_split_redistributes_unfilled_slots():
    # no robotics or quantum at all: total still filled from ai-ml + general
    items = [item(["ai"]) for _ in range(30)] + [item(["general-tech"]) for _ in range(30)]
    out = rank(items, now=NOW, total=20)
    assert len(out) == 20


def test_shows_fewer_only_when_content_is_short():
    out = rank([item(["ai"]) for _ in range(5)], now=NOW, total=20)
    assert len(out) == 5


def test_split_respected_when_content_exists():
    items = [item([f]) for f in ("robotics", "ai", "quantum", "general-tech") for _ in range(20)]
    out = rank(items, now=NOW, total=20)
    counts = {b: sum(i["bucket"] == b for i in out) for b in ("robotics", "ai-ml", "quantum", "general-tech")}
    assert counts == {"robotics": 7, "ai-ml": 7, "quantum": 3, "general-tech": 3}


def test_fresh_window_preferred_before_widening():
    fresh = [item(["robotics"], age_h=10) for _ in range(3)]
    old = [item(["robotics"], age_h=100, weight=5) for _ in range(10)]  # higher weight but stale
    out = rank(fresh + old, now=NOW, total=10)
    robotics = [i for i in out if i["bucket"] == "robotics"]
    # target is 4 (35% of 10): all 3 fresh first, then 1 old to top up; the
    # rest of the old ones only arrive via redistribution
    assert {i["id"] for i in fresh} <= {i["id"] for i in robotics}


def test_arxiv_capped_at_half():
    items = [item(["ai"], source_type="arxiv") for _ in range(40)] + [item(["ai"]) for _ in range(5)]
    out = rank(items, now=NOW, total=20)
    assert sum(i["source_type"] == "arxiv" for i in out) == 10
    assert len(out) == 15  # cap reached, only 5 non-arXiv exist: fewer, not padded


def test_top_tier_excludes_uncovered_arxiv_and_limits_per_bucket():
    items = [item(["ai"], source_type="arxiv", weight=5) for _ in range(5)]
    items += [item(["ai"], weight=4) for _ in range(6)]
    items += [item(["robotics"], weight=3) for _ in range(6)]
    out = rank(items, now=NOW, total=20)
    top = [i for i in out if i["tier"] == "top"]
    assert all(i["source_type"] != "arxiv" for i in top)
    assert sum(i["bucket"] == "ai-ml" for i in top) <= 4
    assert out[0]["tier"] == "top"  # top tier listed first


def test_fluff_ranks_below_real_news():
    pr = item(["quantum"], weight=3, title="Wellington Foundation Receives $20,000 Quantum Grant")
    real = item(["quantum"], weight=3, title="Logical qubits outperform physical qubits")
    out = rank([pr, real], now=NOW)
    assert out[0]["id"] == real["id"]


def test_fluff_never_fills_a_field_target():
    fresh_pr = [item(["quantum"], age_h=2, title=f"Startup {i} Selected to Advance in Program") for i in range(5)]
    older_real = [item(["quantum"], source_type="arxiv", age_h=70) for _ in range(5)]
    filler = [item(["ai"]) for _ in range(40)]
    out = rank(fresh_pr + older_real + filler, now=NOW, total=20)
    ids = {i["id"] for i in out}
    assert not ids & {i["id"] for i in fresh_pr}  # enough real content: no fluff at all
    assert {i["id"] for i in older_real[:3]} <= ids


def test_fluff_used_only_as_last_resort():
    out = rank([item(["ai"]), item(["ai"], title="Lab Receives $1M Grant")], now=NOW, total=5)
    assert len(out) == 2
    assert out[-1]["title"].startswith("Lab") and out[-1]["tier"] == "more"


def test_top_tier_caps_per_outlet():
    items = [dict(item(["ai"], weight=5), outlet="Nature") for _ in range(8)]
    items += [dict(item(["robotics"], weight=3), outlet=f"O{i}") for i in range(8)]
    out = rank(items, now=NOW, total=16)
    assert sum(i["tier"] == "top" and i["outlet"] == "Nature" for i in out) == 3


def test_vague_title_not_top():
    out = rank([item(["ai"], weight=5, title="Farewell"), item(["ai"], title="A clear four word title")], now=NOW)
    assert {i["title"]: i["tier"] for i in out} == {"Farewell": "more", "A clear four word title": "top"}


def test_deals_excluded():
    out = rank([item(["general-tech"], title="2026's Best Black Friday Deals"),
                item(["general-tech"], title="You can save $20 on a power bank"),
                item(["general-tech"], title="Samsung tests photo angle feature")], now=NOW)
    assert [i["title"] for i in out] == ["Samsung tests photo angle feature"]


def test_hn_points_boost_capped():
    a = dict(item(["general-tech"]), points=900)
    b = dict(item(["general-tech"]), points=None)
    out = rank([a, b], now=NOW)
    assert out[0]["id"] == a["id"]
    assert out[0]["score"] - out[1]["score"] == 2.0


def test_coverage_boosts_score():
    a, b = item(["ai"], coverage=3), item(["ai"], coverage=1)
    out = rank([a, b], now=NOW)
    assert out[0]["id"] == a["id"]
