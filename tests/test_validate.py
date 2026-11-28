from pipeline.learn import validate as v

ALLOWED = [{"title": "Wikipedia: Qubit", "url": "https://en.wikipedia.org/wiki/Qubit"},
           {"title": "Paper", "url": "https://arxiv.org/abs/1"}]


def lesson(**over):
    L = {"mode": "extractive", "tldr": "A qubit is a unit.", "deeper": "It has <math><mi>x</mi></math>.",
         "sources": [{"title": "W", "url": "https://en.wikipedia.org/wiki/Qubit"}],
         "connections": ["Bit"], "quiz": [], "diagram": None, "researcher_talk": None}
    L.update(over)
    return L


def quiz(n=3):
    return [{"question": f"q{i}", "choices": ["a", "b", "c", "d"], "answer_index": 2, "explanation": "e"}
            for i in range(n)]


def test_valid_extractive_lesson():
    assert v.validate(lesson(), ALLOWED) == ([], [])


def test_rejects_unfetched_sources_and_urls():
    errs, _ = v.validate(lesson(llm_sources=[{"title": "x", "url": "https://made.up/paper"}],
                                history="See https://arxiv.org/abs/1, and https://fake.example/x."), ALLOWED)
    assert any("made.up" in e for e in errs)
    assert any("fake.example" in e for e in errs)
    assert not any("arxiv.org/abs/1" in e for e in errs)  # fetched URL (trailing comma stripped) is fine


def test_rejects_html_but_allows_mathml():
    errs, _ = v.validate(lesson(deeper="<math><mi>x</mi></math> <img src=x onerror=y> <script>"), ALLOWED)
    assert errs == ["deeper contains HTML tags: ['img', 'script']"]


def test_llm_lesson_needs_three_wellformed_questions():
    bad = quiz(2) + [{"question": "q", "choices": ["a", "a"], "answer_index": 0, "explanation": "e"}]
    errs, _ = v.validate(lesson(mode="llm", quiz=bad), ALLOWED)
    assert "quiz[2] malformed" in errs and not any("must have" in e for e in errs)
    errs, _ = v.validate(lesson(mode="llm", quiz=quiz(3)[:1] + [{**quiz(1)[0], "answer_index": 4}]), ALLOWED)
    assert any("must have 3" in e for e in errs) and "quiz[1] malformed" in errs
    assert v.validate(lesson(mode="llm", quiz=quiz()), ALLOWED) == ([], [])


def test_required_fields_and_researcher_talk():
    errs, _ = v.validate(lesson(tldr=" ", researcher_talk={"terms": [{"term": "x"}]}), ALLOWED)
    assert "tldr is empty" in errs and "researcher_talk malformed" in errs


def test_diagram_errors_are_separate(monkeypatch):
    monkeypatch.setattr(v, "_mmdc", lambda: None)
    errs, derrs = v.validate(lesson(diagram="not mermaid"), ALLOWED)
    assert errs == [] and derrs == ["diagram does not start with a Mermaid diagram type"]
    assert v.validate(lesson(diagram="flowchart TD\n A-->B"), ALLOWED) == ([], [])  # unchecked without mmdc
    assert v.drop_diagram(lesson(diagram="x", diagram_caption="c"))["diagram"] is None


def test_connection_candidates_verified(monkeypatch):
    monkeypatch.setattr(v.topic_map, "_resolve", lambda ts: {"Bloch sphere": ("Bloch sphere", "Q1"),
                                                             "IBM": ("IBM", "Q2")})
    monkeypatch.setattr(v.topic_map, "_classify", lambda qs: ({"Q2"}, {"Q1", "Q2"}))
    doc = {"topics": [{"title": "Bit"}]}
    out = v.connection_candidates([{"field": "quantum", "connections": ["Bit", "Bloch sphere", "IBM", "Made up"]}], doc)
    assert out == [{"title": "Bloch sphere", "field": "quantum", "level": "intermediate", "origin": "connection"}]
