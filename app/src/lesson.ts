// Step 9b-9d: one lesson.
// Order: TL;DR -> Intuition -> Diagram -> Deeper -> History -> How researchers talk about it
//        -> Real world -> Connections -> Quick check -> (Further reading) -> Sources (always last)
import type { View } from "./main";
import { toast } from "./main";
import { FIELD_LABEL, loadIndex, loadLesson, normKey } from "./data";
import type { Lesson } from "./data";
import { escapeHtml as esc, renderMarkdown, renderMermaid } from "./render";
import { del, get, getPref, put, setPref } from "./store";
import { enrol, flashcardWidget, quizWidget } from "./review";

const LEVEL_LABEL = { intro: "Intro", intermediate: "Intermediate", advanced: "Advanced" } as const;

function section(title: string, body: string | null | undefined, cls = "prose"): string {
  return body ? `<section><h2 class="section-label">${title}</h2><div class="${cls}">${body}</div></section>` : "";
}

function figureHtml(L: Lesson): string {
  const f = L.figure;
  if (!f) return "";
  const lic = f.license_url
    ? `<a href="${esc(f.license_url)}" target="_blank" rel="noopener noreferrer">${esc(f.license)}</a>`
    : esc(f.license);
  return `<figure>
    <img src="${esc(f.src)}" alt="${esc(f.description || L.title)}" loading="lazy" decoding="async">
    <figcaption>${esc(f.description)} — ${esc(f.author)}, ${lic}, via
      <a href="${esc(f.page)}" target="_blank" rel="noopener noreferrer">Wikimedia Commons</a></figcaption>
  </figure>`;
}

function researcherTalk(L: Lesson): string | null {
  const rt = L.researcher_talk;
  if (!rt?.terms?.length) return null;
  return `<dl class="terms">${rt.terms.map((t) => `<dt>${esc(t.term)}</dt><dd>${renderMarkdown(t.definition, true)}</dd>`).join("")}</dl>
    ${rt.open_questions?.length ? `<p><strong>Open questions</strong></p><ul>${rt.open_questions.map((q) => `<li>${renderMarkdown(q, true)}</li>`).join("")}</ul>` : ""}
    ${rt.conversation_line ? `<p class="note">💬 ${renderMarkdown(rt.conversation_line, true)}</p>` : ""}`;
}

function sourcesHtml(L: Lesson): string {
  const a = L.attribution;
  return `<section><h2 class="section-label">Sources</h2>
    <ol class="sources">${L.sources.map((s) =>
      `<li><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title)}</a></li>`).join("")}</ol>
    ${a ? `<p class="meta attribution">${esc(a.text)}
      <a href="${esc(a.license_url)}" target="_blank" rel="noopener noreferrer">Licence</a></p>` : ""}
  </section>`;
}

function furtherReading(L: Lesson): string | null {
  if (!L.further_reading?.length) return null;
  return L.further_reading.map((p) => `<details class="paper"><summary>
      <a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.title)}</a>
      <span class="meta">${esc(p.authors.join(", "))}${p.published ? ` · ${p.published.slice(0, 4)}` : ""}${
        p.kind === "survey" ? " · survey" : ""}</span></summary>
      <p>${esc(p.summary)}</p></details>`).join("");
}

async function markSeen(L: Lesson): Promise<void> {
  if (await get("seen_lessons", L.id)) return;
  await put("seen_lessons", { id: L.id, at: new Date().toISOString(), field: L.field, level: L.level, title: L.title });
}

const lesson: View = async (el, id) => {
  if (!id) throw new Error("no lesson id");
  const [L, index, saved] = await Promise.all([
    loadLesson(id),
    loadIndex().catch(() => ({ lessons: [] })),
    get("saved", `lesson:${id}`),
  ]);
  const byKey = new Map(index.lessons.map((l) => [normKey(l.title), l.id]));

  const diagramSlot = L.diagram
    ? `<div class="diagram" id="diagram"></div>${L.diagram_caption ? `<p class="meta">${esc(L.diagram_caption)}</p>` : ""}`
    : figureHtml(L);
  const conns = L.connections.map((c) => {
    const lid = byKey.get(normKey(c));
    return lid
      ? `<a class="chip small" href="#/lesson/${encodeURIComponent(lid)}">◎ ${esc(c)}</a>`
      : `<button class="chip small" data-term="${esc(c)}">${esc(c)}</button>`;
  }).join("");
  const hasCheck = L.quiz.length > 0 || L.cards.length > 0;

  el.innerHTML = `
    <nav class="back"><a href="#/learn" class="icon-btn" aria-label="Back to Learn">‹</a>
      <button class="icon-btn save" aria-label="Save lesson" aria-pressed="${!!saved}">${saved ? "★" : "☆"}</button></nav>
    <article class="lesson">
      <div class="meta"><span class="field-tag ${L.field}">${FIELD_LABEL[L.field]}</span>
        <span>${LEVEL_LABEL[L.level] ?? ""}</span>${L.tags.includes("trending") ? "<span>· in the news</span>" : ""}</div>
      <h1 class="lesson-title">${esc(L.title)}</h1>
      ${L.tldr ? `<p class="tldr">${renderMarkdown(L.tldr, true)}</p>` : ""}
      ${section("Intuition", renderMarkdown(L.intuition))}
      ${diagramSlot ? `<section><h2 class="section-label">${L.diagram ? "Diagram" : "Figure"}</h2>${diagramSlot}</section>` : ""}
      ${section("Deeper", renderMarkdown(L.deeper))}
      <div id="seen-mark" aria-hidden="true"></div>
      ${L.diagram && L.figure ? section("Figure", figureHtml(L), "") : ""}
      ${section("History", renderMarkdown(L.history))}
      ${section("How researchers talk about it", researcherTalk(L))}
      ${section("Real world", renderMarkdown(L.real_world))}
      ${section("Connections", conns, "chips wrap")}
      ${hasCheck ? `<section><h2 class="section-label">Quick check</h2><div id="check"></div></section>` : ""}
      ${section("Further reading", furtherReading(L), "")}
      ${sourcesHtml(L)}
    </article>`;

  if (L.diagram) renderMermaid(el.querySelector<HTMLElement>("#diagram")!, L.diagram);

  // 9c: seen once you scroll past Deeper (or finish the check)
  const mark = el.querySelector<HTMLElement>("#seen-mark")!;
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting && e.boundingClientRect.top < 0) {
        io.disconnect();
        markSeen(L).then(() => (hasCheck ? undefined : enrol(L, 0)));
      }
    }
  });
  io.observe(mark);

  // 9d: quick check -> results, seen, first FSRS review
  const check = el.querySelector<HTMLElement>("#check");
  if (check && L.quiz.length) {
    quizWidget(check, L.quiz, async (wrong) => {
      await put("quiz_results", { key: `${L.id}:${Date.now()}`, id: L.id, at: new Date().toISOString(),
                                  correct: L.quiz.length - wrong, total: L.quiz.length });
      await markSeen(L);
      await enrol(L, wrong);
      toast(wrong >= 2 ? "Added to your review queue" : "Nice — scheduled for review later");
    });
  } else if (check && L.cards.length) {
    flashcardWidget(check, L.cards[0], async () => {
      await markSeen(L);
      await enrol(L, 0);
    });
  }

  el.addEventListener("click", async (e) => {
    const t = e.target as HTMLElement;
    const term = t.closest<HTMLButtonElement>("[data-term]");
    if (term) {
      const queued = await getPref<string[]>("queued_terms", []);
      if (!queued.includes(term.dataset.term!)) await setPref("queued_terms", [...queued, term.dataset.term!]);
      toast("Lesson coming soon");
      return;
    }
    const save = t.closest<HTMLButtonElement>(".save");
    if (save) {
      const on = save.getAttribute("aria-pressed") !== "true";
      if (on) await put("saved", { key: `lesson:${L.id}`, kind: "lesson", id: L.id, title: L.title, field: L.field,
                                   savedAt: new Date().toISOString() });
      else await del("saved", `lesson:${L.id}`);
      save.setAttribute("aria-pressed", String(on));
      save.textContent = on ? "★" : "☆";
      toast(on ? "Saved" : "Removed from saved");
    }
  });
};
export default lesson;
