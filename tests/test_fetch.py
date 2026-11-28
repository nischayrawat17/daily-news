from datetime import datetime, timezone

import pytest

from pipeline.common.fetchers import canonical_url, clean_snippet, clean_text


@pytest.mark.parametrize("raw, expected", [
    ("Nature, Published online: 27 November 2026; doi:10.1038/d41586-026-03800-x Wernicke's area is known for processing spoken words",
     "Wernicke's area is known for processing spoken words"),
    ("Science, Volume 394, Issue 6827, Page 945-945, November 2026.", ""),
    ("Science Robotics, Volume 11, Issue 120, November 2026.", ""),
    ("Scientists are inventing new ways to search for dark matter. The post Novel Experiments first appeared on Quanta Magazine.",
     "Scientists are inventing new ways to search for dark matter."),
    ("Insider Brief PRESS RELEASE — The Gyeonggi Quantum Innovation Forum was hosted this week",
     "The Gyeonggi Quantum Innovation Forum was hosted this week"),
    ("Generative AI", ""),
    ("Article URL: https://x.com/a Comments URL: https://news.ycombinator.com/item?id=1 Points: 247 # Comments: 90", ""),
    ("Detailed estimate going back to 1800 shows how much carbon is being liberated.",
     "Detailed estimate going back to 1800 shows how much carbon is being liberated."),
])
def test_clean_snippet_removes_publisher_boilerplate(raw, expected):
    assert clean_snippet(raw) == expected
from pipeline.news.fetch import normalize, tag_fields


def test_canonical_url_strips_tracking_and_normalizes():
    a = canonical_url("http://www.Example.com/post/?utm_source=rss&id=3#comments")
    b = canonical_url("https://example.com/post?id=3")
    assert a == b == "https://example.com/post?id=3"


def test_canonical_url_arxiv_versions_collapse():
    assert canonical_url("http://arxiv.org/abs/2411.01234v2") == canonical_url("https://arxiv.org/pdf/2411.01234")


def test_clean_text_strips_html_and_trims():
    assert clean_text("<p>Hello &amp; <b>world</b></p>") == "Hello & world"
    out = clean_text("word " * 200, limit=20)
    assert len(out) <= 21 and out.endswith("…")


def test_tag_fields_adds_keyword_fields_and_drops_general():
    assert tag_fields("New qubit design", ["general-tech"]) == ["quantum"]
    assert tag_fields("Bridge engineering", ["general-tech"]) == ["general-tech"]
    assert tag_fields("Humanoid robot learns via reinforcement learning", []) == ["ml", "robotics"]


def test_topic_filter_drops_non_tech_science_only():
    nature = {"name": "Nature", "type": "rss", "weight": 5, "fields": ["general-tech"], "topic_filter": True}
    raw = lambda t: {"title": t, "url": "https://n.com/x", "snippet": "", "published": None}
    assert not normalize(raw("The haunting loveliness of boglands"), nature)["on_topic"]
    assert normalize(raw("A new semiconductor for faster chips"), nature)["on_topic"]
    assert normalize(raw("Qubits that last longer"), nature)["on_topic"]  # field match
    assert not normalize(raw("Site scaffolding in biopolymers with RFdiffusion3"), nature)["on_topic"]
    assert not normalize(raw("An engineered cohesion system in mammalian eggs"), nature)["on_topic"]
    ars_tech = {"name": "Ars", "type": "rss", "weight": 3, "fields": ["general-tech"]}
    assert normalize(raw("The haunting loveliness of boglands"), ars_tech)["on_topic"]  # no filter


def test_normalize_shape():
    raw = {"title": "T", "url": "https://x.com/a?utm_medium=x", "snippet": "s",
           "published": datetime(2026, 11, 27, tzinfo=timezone.utc)}
    src = {"name": "X", "type": "rss", "weight": 3, "fields": ["ai"]}
    item = normalize(raw, src)
    assert item["canonical_url"] == "https://x.com/a"
    assert len(item["id"]) == 40
    assert item["published"] == "2026-11-27T00:00:00+00:00"
    assert item["fields"] == ["ai"]
