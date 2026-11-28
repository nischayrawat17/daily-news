from pipeline.learn import write_lesson as wl
from pipeline.learn.ground import WIKI_LICENSE
from pipeline.learn.topic_map import norm_key


def test_split_sentences_respects_abbreviations_and_math():
    text = ("Named after Rudolf E. Kalman, e.g. in the U.S. Navy. Value is <math><mi>x</mi><mo>.</mo> "
            "<mi>Y</mi></math> here. Done!")
    assert wl.split_sentences(text) == [
        "Named after Rudolf E. Kalman, e.g. in the U.S. Navy.",
        "Value is <math><mi>x</mi><mo>.</mo> <mi>Y</mi></math> here.",
        "Done!",
    ]


def grounding(**over):
    g = {
        "title": "Qubit", "field": "quantum",
        "wikipedia": {"title": "Qubit", "url": "https://en.wikipedia.org/wiki/Qubit", "revision": 7,
                      "lead": "A qubit is a unit. It uses superposition. Measurement collapses it.",
                      "sections": [{"title": "Standard representation", "text": "Bloch sphere text."}],
                      "history": None, "applications": {"title": "Uses", "text": "Quantum computers."},
                      "license": WIKI_LICENSE},
        "figure": None, "papers": [],
        "links": ["Quantum superposition", "Bloch sphere", "Bit", "Qubit", "Unrelated page"],
        "allowed_sources": [{"kind": "wikipedia", "title": "Wikipedia: Qubit", "url": "https://en.wikipedia.org/wiki/Qubit"}],
    }
    g.update(over)
    return g


KNOWN = {norm_key(t): t for t in ["Quantum superposition", "Bloch sphere", "Bit", "Qubit", "Cat state"]}
TOPIC = {"id": "qubit", "title": "Qubit", "field": "quantum", "level": "intro", "tags": []}


def test_extractive_lesson_shape():
    L = wl.write_lesson(TOPIC, grounding(), KNOWN)
    assert L["mode"] == "extractive"
    assert L["tldr"] == "A qubit is a unit. It uses superposition."
    assert L["deeper"].startswith("Measurement collapses it.\n\n### Standard representation")
    assert L["real_world"] == "Quantum computers." and L["history"] is None
    # bank topics only, never itself, most central first ("superposition" is in the lead)
    assert L["connections"][:2] == ["Quantum superposition", "Bloch sphere"] and "Qubit" not in L["connections"]
    assert L["cards"] == [{"front": "What is Qubit?", "back": L["tldr"]}]
    assert L["sources"] == [{"title": "Wikipedia: Qubit", "url": "https://en.wikipedia.org/wiki/Qubit"}]
    assert "CC BY-SA 4.0" in L["attribution"]["text"] and L["quiz"] == []


def test_paper_only_grounding():
    papers = [{"title": "A survey", "url": "https://arxiv.org/abs/1", "summary": "First. Second. Third."},
              {"title": "Another", "url": "https://arxiv.org/abs/2", "summary": "More."}]
    L = wl.write_lesson(TOPIC, grounding(wikipedia=None, papers=papers, links=[]), KNOWN)
    assert L["tldr"] == "First. Second." and "### A survey" in L["deeper"] and L["attribution"] is None


class FakeLLM:
    enabled = True

    def __init__(self, result=None, exc=None):
        self.result, self.exc, self.calls = result, exc, []

    def complete_json(self, system, user, schema):
        self.calls.append(user)
        if self.exc:
            raise self.exc
        return self.result


def test_llm_lesson_fills_spec_fields_and_keeps_grounded_parts():
    ai = {"tldr": "Two sentences. Here.", "intuition": "Like a coin.", "diagram": "flowchart TD\n A-->B",
          "quiz": [{"question": "q", "choices": ["a", "b", "c", "d"], "answer_index": 1, "explanation": "e"}],
          "connections": ["Bloch sphere"], "sources": [{"title": "W", "url": "https://en.wikipedia.org/wiki/Qubit"}]}
    llm = FakeLLM(ai)
    L = wl.write_lesson(TOPIC, grounding(), KNOWN, llm, feedback="bad mermaid")
    assert L["mode"] == "llm" and L["intuition"] == "Like a coin." and L["quiz"][0]["answer_index"] == 1
    assert L["real_world"] == "Quantum computers."           # model left it empty -> extractive kept
    assert L["sources"][0]["url"] == "https://en.wikipedia.org/wiki/Qubit"  # sources always from grounding
    assert L["cards"][0]["back"] == "Two sentences. Here."
    assert "bad mermaid" in llm.calls[0] and "# Allowed sources" in llm.calls[0]


def test_llm_failure_falls_back_to_extractive():
    from pipeline.common.llm import LLMJSONError, LLMUnavailable
    for exc in (LLMJSONError("x"), LLMUnavailable("x")):
        assert wl.write_lesson(TOPIC, grounding(), KNOWN, FakeLLM(exc=exc))["mode"] == "extractive"
