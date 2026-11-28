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


def test_phrases_skip_stopword_edges_and_plain_single_words():
    p = tm._phrases("How the new Flow matching model beats LLM baselines")
    assert "Flow matching" in p and "LLM" in p and "Flow matching model" in p
    assert "the new" not in p and "model" not in p and "How the" not in p


def test_variants_add_sentence_case():
    assert tm._variants("Flow Matching") == ["Flow Matching", "Flow matching"]
    assert tm._variants("LLM") == ["LLM"]


def test_field_of_intro():
    assert tm.field_of("A humanoid robot is a robot resembling the human body.") == "robotics"
    assert tm.field_of("Flow matching is a method for training generative models in machine learning.") == "ai-ml"
    assert tm.field_of("A semiconductor chip is used in electronics.") == "general-tech"
    assert tm.field_of("Technology is the application of knowledge.") is None  # one generic word isn't enough
    assert tm.field_of("Paris is the capital of France.") is None


def test_news_term_candidates(monkeypatch):
    news = {"items": [
        {"title": "Flow matching beats diffusion for robot control", "summary": "", "tier": "top"},
        {"title": "Why flow matching is everywhere", "summary": "Researchers at Boston Dynamics agree."},
        {"title": "Transformer news", "summary": "", "key_terms": ["Mixture of experts"]},
    ]}
    doc = {"topics": [{"title": "Transformer (deep learning)"}]}
    pages = {"Flow matching": ("Flow matching", "Q1"), "Boston Dynamics": ("Boston Dynamics", "Q2"),
             "Mixture of experts": ("Mixture of experts", "Q3"), "Paris": ("Paris", "Q4")}
    seen = {}

    def resolve(titles):
        seen["lookups"] = titles
        return {t: pages[t] for t in titles if t in pages}

    monkeypatch.setattr(tm, "_resolve", resolve)
    monkeypatch.setattr(tm, "_classify", lambda q: ({"Q2"}, {"Q1", "Q2", "Q3"}))
    monkeypatch.setattr(tm, "_extracts", lambda ts: {
        "Flow matching": "Flow matching trains generative models in machine learning.",
        "Mixture of experts": "Mixture of experts is a machine learning technique."})
    out = tm.news_term_candidates(doc, news)
    titles = [c["title"] for c in out]
    assert titles[0] == "Mixture of experts"          # LLM key term ranks first
    assert "Flow matching" in titles and "Boston Dynamics" not in titles
    assert all(c["origin"] == "news" and c["tags"] == ["trending"] and c["field"] == "ai-ml" for c in out)
    assert not any(tm.norm_key(t) == "transformer" for t in seen["lookups"])  # known topics never looked up


def test_seed_candidates_parse():
    seeds = tm.seed_candidates()
    assert len(seeds) > 150
    ak = next(s for s in seeds if s["title"] == "AlexNet")
    assert ak == {"title": "AlexNet", "field": "ai-ml", "level": "intermediate", "origin": "seed", "tags": ["history"]}
