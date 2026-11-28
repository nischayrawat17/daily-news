// Step 8: News screen.
import type { View } from "./main";
import { rerender, toast } from "./main";
import { FIELD_LABEL, loadIndex, loadNews, normKey, timeAgo } from "./data";
import type { IndexEntry, NewsItem } from "./data";
import { escapeHtml as esc } from "./render";
import { all, del, getPref, keys, put, setPref } from "./store";

type Filter = "all" | "robotics" | "ai-ml" | "quantum" | "general-tech" | "intersections" | "saved";
const FILTERS: [Filter, string][] = [
  ["all", "All"], ["robotics", "Robotics"], ["ai-ml", "AI/ML"], ["quantum", "Quantum"],
  ["general-tech", "Tech"], ["intersections", "Intersections"], ["saved", "Saved"],
];
const MAX_TERM_CHIPS = 4;

interface SavedNews { key: string; kind: "news"; id: string; title: string; savedAt: string; item: NewsItem }

let filter: Filter = "all";
let fresh = false;

/** Lessons whose title appears in the story (word-bounded), so stories link into Learn even without an LLM. */
function lessonMatcher(lessons: IndexEntry[]) {
  const entries = lessons
    .map((l) => ({ l, name: l.title.replace(/\s*\([^)]*\)/g, "").toLowerCase() }))
    // short one-word names ("Bit", "Agent") match too much ordinary prose
    .filter(({ name }) => name.includes(" ") || name.length >= 6)
    .map(({ l, name }) => ({ l, re: new RegExp(`\\b${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`, "i") }));
  return (text: string) => entries.filter(({ re }) => re.test(text)).map(({ l }) => l);
}

function termChips(item: NewsItem, byKey: Map<string, IndexEntry>, match: (t: string) => IndexEntry[]): string {
  const chips: { label: string; id?: string }[] = [];
  const seen = new Set<string>();
  for (const term of item.key_terms ?? []) {
    const k = normKey(term);
    if (seen.has(k)) continue;
    seen.add(k);
    chips.push({ label: term, id: byKey.get(k)?.id });
  }
  for (const l of match(`${item.title} ${item.summary ?? ""}`)) {
    const k = normKey(l.title);
    if (seen.has(k)) continue;
    seen.add(k);
    chips.push({ label: l.title.replace(/\s*\([^)]*\)/g, ""), id: l.id });
  }
  if (!chips.length) return "";
  return `<div class="chips" aria-label="Learn more">${chips.slice(0, MAX_TERM_CHIPS).map((c) =>
    `<button class="chip small" data-term="${esc(c.label)}" ${c.id ? `data-lesson="${esc(c.id)}"` : ""}>${
      c.id ? "◎ " : ""}${esc(c.label)}</button>`).join("")}</div>`;
}

function card(item: NewsItem, saved: boolean, chips: string): string {
  const sources = [...item.sources, ...item.also_covered_by.map((s) => ({ title: s.source, url: s.url }))];
  return `<article class="card" data-id="${esc(item.id)}">
    <div class="meta">
      <span class="field-tag ${item.bucket}">${FIELD_LABEL[item.bucket]}${item.intersection ? " ×" : ""}</span>
      <span>${esc(item.source)}</span>
      ${item.published ? `<time datetime="${esc(item.published)}">${timeAgo(item.published)}</time>` : ""}
      ${item.coverage > 1 ? `<span>· ${item.coverage} outlets</span>` : ""}
    </div>
    <h2><a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${esc(item.title)}</a></h2>
    ${item.summary ? `<p class="summary">${esc(item.summary)}</p>` : ""}
    ${item.why_it_matters ? `<p><strong>Why it matters:</strong> ${esc(item.why_it_matters)}</p>` : ""}
    ${chips}
    <div class="card-foot">
      <details class="srcs"><summary>Sources (${sources.length})</summary>
        <ol class="sources">${sources.map((s) =>
          `<li><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title ?? s.url)}</a></li>`).join("")}</ol>
        ${item.summary_source === "original" ? `<p class="meta">Summary text is the publisher's own description.</p>` : ""}
      </details>
      <button class="icon-btn save" aria-label="Save" aria-pressed="${saved}">${saved ? "★" : "☆"}</button>
    </div>
  </article>`;
}

function updatedLine(iso: string): string {
  const d = new Date(iso);
  const today = new Date().toDateString() === d.toDateString();
  const t = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `Updated ${today ? "today" : d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })} at ${t}`;
}

const news: View = async (el) => {
  const [doc, index, savedKeys] = await Promise.all([
    loadNews(fresh),
    loadIndex(fresh).catch(() => ({ lessons: [] as IndexEntry[] })),
    keys("saved"),
  ]);
  fresh = false;
  const byKey = new Map(index.lessons.map((l) => [normKey(l.title), l]));
  const match = lessonMatcher(index.lessons);

  let items: NewsItem[];
  if (filter === "saved") {
    items = (await all<SavedNews>("saved")).filter((s) => s.kind === "news")
      .sort((a, b) => b.savedAt.localeCompare(a.savedAt)).map((s) => s.item);
  } else {
    items = doc.items.filter((i) =>
      filter === "all" ? true : filter === "intersections" ? i.intersection : i.bucket === filter);
  }
  const top = filter === "saved" ? items : items.filter((i) => i.tier === "top");
  const more = filter === "saved" ? [] : items.filter((i) => i.tier !== "top");
  const render = (list: NewsItem[]) =>
    list.map((i) => card(i, savedKeys.has(`news:${i.id}`), termChips(i, byKey, match))).join("");

  el.innerHTML = `
    <header class="page-head"><h1>News</h1>
      <button class="icon-btn" id="refresh" aria-label="Refresh">↻</button></header>
    <p class="sub">${updatedLine(doc.generated_at)}${doc.llm === "none" ? "" : " · summaries by AI"}</p>
    <div class="chips" role="toolbar" aria-label="Filter">${FILTERS.map(([f, label]) =>
      `<button class="chip" data-filter="${f}" aria-pressed="${f === filter}">${label}</button>`).join("")}</div>
    ${!items.length ? `<p class="empty">${filter === "saved" ? "Nothing saved yet. Tap ☆ on a story." : "No stories in this filter today."}</p>` : ""}
    ${top.length ? `<h2 class="section-label">${filter === "saved" ? "Saved" : "Top stories"}</h2>${render(top)}` : ""}
    ${more.length ? `<h2 class="section-label">More</h2>${render(more)}` : ""}
  `;

  el.addEventListener("click", async (e) => {
    const t = e.target as HTMLElement;
    const chip = t.closest<HTMLButtonElement>("[data-filter]");
    if (chip) {
      filter = chip.dataset.filter as Filter;
      rerender();
      return;
    }
    if (t.closest("#refresh")) {
      fresh = true;
      rerender();
      return;
    }
    const term = t.closest<HTMLButtonElement>("[data-term]");
    if (term) {
      if (term.dataset.lesson) {
        location.hash = `#/lesson/${encodeURIComponent(term.dataset.lesson)}`;
      } else {
        const queued = await getPref<string[]>("queued_terms", []);
        if (!queued.includes(term.dataset.term!)) await setPref("queued_terms", [...queued, term.dataset.term!]);
        toast("Lesson coming soon");
      }
      return;
    }
    const save = t.closest<HTMLButtonElement>(".save");
    if (save) {
      const id = save.closest<HTMLElement>("[data-id]")!.dataset.id!;
      const key = `news:${id}`;
      const on = save.getAttribute("aria-pressed") !== "true";
      if (on) {
        const item = (filter === "saved" ? items : doc.items).find((i) => i.id === id)!;
        await put<SavedNews>("saved", { key, kind: "news", id, title: item.title, savedAt: new Date().toISOString(), item });
      } else {
        await del("saved", key);
      }
      save.setAttribute("aria-pressed", String(on));
      save.textContent = on ? "★" : "☆";
      toast(on ? "Saved" : "Removed from saved");
    }
  });

  pullToRefresh(el, () => {
    fresh = true;
    rerender();
  });
};

/** iOS standalone PWAs have no native pull-to-refresh. */
export function pullToRefresh(el: HTMLElement, onRefresh: () => void): void {
  let startY = -1;
  const THRESHOLD = 80;
  el.addEventListener("touchstart", (e) => { startY = scrollY <= 0 ? e.touches[0].clientY : -1; }, { passive: true });
  el.addEventListener("touchmove", (e) => {
    if (startY < 0) return;
    const dy = e.touches[0].clientY - startY;
    el.style.transform = dy > 0 ? `translateY(${Math.min(dy, THRESHOLD * 1.5) / 3}px)` : "";
  }, { passive: true });
  el.addEventListener("touchend", (e) => {
    if (startY < 0) return;
    const dy = e.changedTouches[0].clientY - startY;
    el.style.transform = "";
    startY = -1;
    if (dy > THRESHOLD) onRefresh();
  });
}

export default news;
