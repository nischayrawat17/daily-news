from datetime import date

from pipeline.common import storage
from pipeline.news import build as b


def test_to_public_shape_drops_internal_fields():
    it = {"id": "1", "title": "T", "url": "https://a", "source": "A", "source_type": "rss", "published": None,
          "fields": ["ai"], "bucket": "ai-ml", "tier": "top", "score": 5.0, "coverage": 2, "intersection": False,
          "summary": "s", "why_it_matters": None, "key_terms": [], "level": None, "summary_source": "original",
          "also_covered_by": [{"source": "B", "url": "https://b"}],
          "canonical_url": "x", "weight": 4, "on_topic": True, "points": 5, "snippet": "s"}
    out = b.to_public(it)
    assert out["kind"] == "article"
    assert out["sources"] == [{"title": "A", "url": "https://a"}, {"title": "B", "url": "https://b"}]
    for internal in ("canonical_url", "weight", "on_topic", "points", "snippet", "source_type"):
        assert internal not in out


def test_hn_items_show_linked_site():
    it = {"id": "1", "title": "T", "url": "https://www.example.org/post", "source": "Hacker News (200+ pts)",
          "outlet": "Hacker News", "source_type": "rss"}
    assert b.to_public(it)["source"] == "example.org via HN"


def test_write_json_atomic_and_prune(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    for d in ("2026-11-01", "2026-11-20", "2026-11-28"):
        storage.write_json(f"news/archive/{d}.json", {"d": d})
    b.prune_archive(date(2026, 11, 28))
    left = sorted(p.stem for p in (tmp_path / "news/archive").glob("*.json"))
    assert left == ["2026-11-20", "2026-11-28"]
    assert not list(tmp_path.rglob("*.tmp"))


def test_build_refuses_to_publish_when_fetch_breaks(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(b, "fetch_all", lambda now: [])
    assert b.build() == 1
    assert not (tmp_path / "news/latest.json").exists()
