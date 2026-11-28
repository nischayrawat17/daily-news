from pipeline.learn import topic_map as tm


def test_norm_key_merges_disambiguation_and_case():
    assert tm.norm_key("Transformer (deep learning)") == tm.norm_key("transformer")
    assert tm.norm_key("Vision–language–action model") == tm.norm_key("vision-language-action model")
    assert tm.norm_key("Grover's algorithm") == "grover s algorithm"


def test_slug():
    assert tm.slug("Denavit–Hartenberg parameters") == "denavit-hartenberg-parameters"
    assert tm.slug("A* search algorithm") == "a-search-algorithm"


def test_add_topics_dedupes_and_validates():
    doc = {"topics": []}
    n = tm.add_topics(doc, [
        {"title": "Transformer (deep learning)", "field": "ai-ml", "level": "intermediate", "origin": "seed"},
        {"title": "transformer", "field": "ai-ml", "origin": "news"},          # dup
        {"title": "List of robots", "field": "robotics", "origin": "wiki"},     # non-concept title
        {"title": "Some term", "field": None, "origin": "news"},                # no field
        {"title": "Diffusion policy", "field": "robotics", "level": "bogus", "origin": "news"},
    ])
    assert n == 2
    assert [t["title"] for t in doc["topics"]] == ["Transformer (deep learning)", "Diffusion policy"]
    assert doc["topics"][1]["level"] == "intermediate" and doc["topics"][1]["status"] == "queued"


def test_slug_collision_gets_unique_id():
    # an existing topic already owns the slug, under a different title
    doc = {"topics": [{"id": "kalman-filter", "title": "Something else"}]}
    tm.add_topics(doc, [{"title": "Kalman filter", "field": "robotics", "origin": "seed"}])
    assert doc["topics"][1]["id"] == "kalman-filter-x"


def test_filter_concepts_uses_wikidata(monkeypatch):
    monkeypatch.setattr(tm, "_wikidata_ids", lambda titles: {
        "Kalman filter": "Q1", "Rodney Brooks": "Q2", "Boston Dynamics": "Q3", "Untyped thing": "Q4"})
    monkeypatch.setattr(tm, "_classify", lambda qids: ({"Q2", "Q3"}, {"Q1", "Q2", "Q3"}))
    out = tm.filter_concepts(["Kalman filter", "Rodney Brooks", "Boston Dynamics", "Untyped thing",
                              "No wikidata", "Outline of robotics"])
    assert out == ["Kalman filter"]


def test_seed_candidates_parse():
    seeds = tm.seed_candidates()
    assert len(seeds) > 150
    ak = next(s for s in seeds if s["title"] == "AlexNet")
    assert ak == {"title": "AlexNet", "field": "ai-ml", "level": "intermediate", "origin": "seed", "tags": ["history"]}
