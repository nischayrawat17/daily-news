// Step 9f: progress -- counts per field and level, finished topics, saved lessons, search.
import type { View } from "./main";
import { FIELD_LABEL, loadIndex } from "./data";
import type { Field, IndexEntry, Level } from "./data";
import { escapeHtml as esc } from "./render";
import { all } from "./store";

interface SeenRow { id: string; at: string }
interface SavedRow { key: string; kind: string; id: string; title: string; savedAt: string }

const FIELDS: Field[] = ["robotics", "ai-ml", "quantum", "general-tech"];
const LEVELS: Level[] = ["intro", "intermediate", "advanced"];
const MAX_RESULTS = 30;

const link = (l: { id: string; title: string }) =>
  `<li><a href="#/lesson/${encodeURIComponent(l.id)}">${esc(l.title)}</a></li>`;

const progress: View = async (el) => {
  const [index, seen, saved] = await Promise.all([loadIndex(), all<SeenRow>("seen_lessons"), all<SavedRow>("saved")]);
  const byId = new Map(index.lessons.map((l) => [l.id, l]));
  const done = seen.map((s) => ({ ...s, l: byId.get(s.id) })).filter((s): s is SeenRow & { l: IndexEntry } => !!s.l)
    .sort((a, b) => b.at.localeCompare(a.at));
  const count = (f: Field, lv?: Level) => done.filter((d) => d.l.field === f && (!lv || d.l.level === lv)).length;
  const avail = (f: Field) => index.lessons.filter((l) => l.field === f).length;
  const savedLessons = saved.filter((s) => s.kind === "lesson").sort((a, b) => b.savedAt.localeCompare(a.savedAt));

  el.innerHTML = `
    <nav class="back"><a href="#/learn" class="icon-btn" aria-label="Back to Learn">‹</a></nav>
    <header class="page-head"><h1>Progress</h1></header>
    <p class="sub">${done.length} of ${index.count} lessons done</p>
    <input type="search" id="q" placeholder="Search ${index.count} lessons" autocomplete="off" aria-label="Search lessons">
    <ul class="results" id="results"></ul>
    <div class="table-wrap"><table class="progress">
      <thead><tr><th></th>${LEVELS.map((lv) => `<th>${lv[0].toUpperCase() + lv.slice(1, 5)}</th>`).join("")}<th>Done</th></tr></thead>
      <tbody>${FIELDS.map((f) => `<tr><th><span class="field-tag ${f}">${FIELD_LABEL[f]}</span></th>
        ${LEVELS.map((lv) => `<td>${count(f, lv)}</td>`).join("")}<td>${count(f)} / ${avail(f)}</td></tr>`).join("")}</tbody>
    </table></div>
    ${savedLessons.length ? `<h2 class="section-label">Saved lessons</h2><ul class="list">${savedLessons.map(link).join("")}</ul>` : ""}
    <h2 class="section-label">Finished</h2>
    ${done.length ? `<ul class="list">${done.map((d) => link(d.l)).join("")}</ul>` : `<p class="empty">Nothing finished yet.</p>`}
  `;

  const results = el.querySelector<HTMLUListElement>("#results")!;
  el.querySelector<HTMLInputElement>("#q")!.addEventListener("input", (e) => {
    const q = (e.target as HTMLInputElement).value.trim().toLowerCase();
    if (!q) {
      results.innerHTML = "";
      return;
    }
    const hits = index.lessons.filter((l) => l.title.toLowerCase().includes(q))
      .sort((a, b) => Number(!a.title.toLowerCase().startsWith(q)) - Number(!b.title.toLowerCase().startsWith(q)))
      .slice(0, MAX_RESULTS);
    results.innerHTML = hits.length ? hits.map(link).join("") : `<li class="meta">No lesson on that yet.</li>`;
  });
};
export default progress;
