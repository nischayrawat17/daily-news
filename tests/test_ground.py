from pipeline.learn import ground as g


def test_html_to_markdown_keeps_only_safe_mathml():
    frag = ('<p>A <b>qubit</b> is <math xmlns="http://www.w3.org/1998/Math/MathML" class="x" onclick="evil()">'
            '<mi mathvariant="normal" href="javascript:x">a</mi><semantics><annotation encoding="application/x-tex">'
            'a</annotation></semantics></math> unit.</p><script>alert(1)</script><img src=x onerror=y>'
            '<a href="http://x">link</a> &lt;tag&gt;')
    md = g.html_to_markdown(frag)
    assert "**qubit**" in md
    assert '<math><mi mathvariant="normal">a</mi><semantics></semantics></math>' in md
    assert "onclick" not in md and "href" not in md and "alert" not in md and "<img" not in md
    assert "&lt;tag&gt;" in md  # page text stays escaped


def test_split_sections_folds_subsections_and_cleans_headings():
    md = "Lead text.\n== History ==\nOld.\n=== Early ===\nEarlier.\n== *See also* ==\nX\n"
    lead, secs = g.split_sections(md)
    assert lead == "Lead text."
    assert secs[0]["title"] == "History" and "Early. Earlier." in secs[0]["text"]
    assert secs[1]["title"] == "See also"


def test_trim_never_cuts_inside_math():
    text = "One. Two <math><mi>x</mi><mo>.</mo> </math> three. Four is long enough to cut."
    out = g._trim(text, 20)
    assert out.count("<math") == out.count("</math>")
    assert out == "One. Two <math><mi>x</mi><mo>.</mo> </math> three."


def test_figure_requires_free_commons_licence(monkeypatch):
    def fake(url, params):
        lic = "Fair use" if "Logo" in params["titles"] else "CC BY-SA 4.0"
        return {"query": {"pages": {"1": {"imageinfo": [{
            "url": "https://upload.wikimedia.org/a.png", "thumburl": "https://upload.wikimedia.org/t.png?utm_source=x",
            "descriptionurl": "https://commons.wikimedia.org/wiki/File:A.png", "mime": "image/png",
            "extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": "<a href='u'>Jane</a>"}}}]}}}}

    monkeypatch.setattr(g, "_get", fake)
    f = g.fetch_figure("A.png")
    assert f["license"] == "CC BY-SA 4.0" and f["author"] == "Jane" and f["src"] == "https://upload.wikimedia.org/t.png"
    assert g.fetch_figure("Logo.png") is None
    assert g.fetch_figure(None) is None


def test_arxiv_query_uses_field_categories():
    q = g._arxiv_query("Transformer (deep learning)", "ai-ml", survey=True)
    assert q.startswith('ti:"Transformer" AND (ti:survey') and "cat:cs.LG" in q
    assert "cat:" not in g._arxiv_query("Transistor", "general-tech", survey=False)


def test_ground_skips_ungroundable_and_lists_sources(monkeypatch):
    monkeypatch.setattr(g, "fetch_wikipedia", lambda t: None)
    monkeypatch.setattr(g, "fetch_papers", lambda t, f: [{"title": "P", "url": "https://arxiv.org/abs/1", "kind": "paper"}])
    assert g.ground({"id": "x", "title": "Nothing", "field": "ai-ml"}) is None  # no wiki, < 2 papers

    wiki = {"title": "Qubit", "url": "https://en.wikipedia.org/wiki/Qubit", "image": "Q.svg",
            "license": g.WIKI_LICENSE}
    monkeypatch.setattr(g, "fetch_wikipedia", lambda t: wiki)
    monkeypatch.setattr(g, "fetch_figure", lambda f: {"file": f, "page": "https://commons.wikimedia.org/wiki/File:Q.svg",
                                                     "license": "CC0"})
    monkeypatch.setattr(g, "fetch_links", lambda t: ["Bit"])
    out = g.ground({"id": "qubit", "title": "Qubit", "field": "quantum"})
    assert [s["kind"] for s in out["allowed_sources"]] == ["wikipedia", "figure", "paper"]
    assert out["links"] == ["Bit"]
