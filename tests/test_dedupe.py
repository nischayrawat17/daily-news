from pipeline.news.dedupe import dedupe


def item(title, snippet="", source="A", outlet=None, url=None, weight=3, published="2026-11-27T00:00:00+00:00", fields=("ai",)):
    url = url or f"https://{source.lower().replace(' ', '')}.com/{abs(hash(title))}"
    return {"title": title, "snippet": snippet, "source": source, "outlet": outlet or source,
            "url": url, "canonical_url": url, "weight": weight, "published": published,
            "fields": list(fields)}


SNIP = "Researchers unveiled a humanoid robot that learns household chores from video demonstrations in hours"


def test_exact_url_duplicates_merge_fields_without_coverage():
    a = item("Paper X", url="https://arxiv.org/abs/1", source="arXiv cs.AI", outlet="arXiv", fields=["ai"])
    b = item("Paper X", url="https://arxiv.org/abs/1", source="arXiv cs.LG", outlet="arXiv", fields=["ml"])
    [out] = dedupe([a, b])
    assert out["fields"] == ["ai", "ml"]
    assert out["coverage"] == 1


def test_near_duplicates_group_and_keep_highest_weight():
    a = item("Humanoid robot learns chores from video", SNIP, source="Ars", weight=3)
    b = item("Humanoid robot learns household chores from video", SNIP, source="Nature", weight=5, fields=["robotics"])
    c = item("Quantum error correction milestone", "Logical qubits beat physical qubits", source="Q")
    out = dedupe([a, b, c])
    assert len(out) == 2
    top = next(o for o in out if o["coverage"] == 2)
    assert top["source"] == "Nature"
    assert top["also_covered_by"] == [{"source": "Ars", "url": a["url"]}]
    assert top["fields"] == ["ai", "robotics"]


def test_same_outlet_counts_once():
    a = item("Humanoid robot learns chores from video", SNIP, source="IEEE Spectrum AI", outlet="IEEE Spectrum")
    b = item("Humanoid robot learns household chores from video", SNIP, source="IEEE Spectrum Robotics", outlet="IEEE Spectrum")
    [out] = dedupe([a, b])
    assert out["coverage"] == 1


def test_unrelated_items_stay_separate():
    out = dedupe([item("Alpha beta gamma", "one two three"), item("Delta epsilon", "four five six")])
    assert all(o["coverage"] == 1 and o["also_covered_by"] == [] for o in out)
