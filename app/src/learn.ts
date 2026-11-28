// Step 9a: the Learn feed -- ~10 unseen lessons.
// Fields follow the same soft 35/35/15/15 split as the pipeline (a field
// with nothing unseen gives its slots away); levels aim for 2 intro /
// 5 intermediate / 3 advanced. Lessons arrive foundations-first from the
// pipeline, so within a field the oldest unseen comes first, except
// lessons on concepts that are in the news right now.
import type { View } from "./main";
import { rerender } from "./main";
import { FIELD_LABEL, loadIndex } from "./data";
import type { Field, IndexEntry, Level } from "./data";
import { escapeHtml as esc } from "./render";
import { getPref, keys, setPref } from "./store";
import { dueRows, updateBadge } from "./review";

const FEED_SIZE = 10;
const FIELD_SHARE: Record<Field, number> = { robotics: 0.35, "ai-ml": 0.35, quantum: 0.15, "general-tech": 0.15 };
const LEVEL_SHARE: Record<Level, number> = { intro: 0.2, intermediate: 0.5, advanced: 0.3 };
const LEVEL_LABEL: Record<Level, string> = { intro: "Intro", intermediate: "Intermediate", advanced: "Advanced" };

export function selectFeed(pool: IndexEntry[], n: number): IndexEntry[] {
  const queues = new Map<Field, IndexEntry[]>();
  for (const f of Object.keys(FIELD_SHARE) as Field[]) {
    queues.set(f, pool.filter((l) => l.field === f).sort((a, b) =>
      Number(b.tags.includes("trending")) - Number(a.tags.includes("trending")) || a.created.localeCompare(b.created)));
  }
  const credit: Record<string, number> = {};
  const levelCount: Record<Level, number> = { intro: 0, intermediate: 0, advanced: 0 };
  const out: IndexEntry[] = [];
  while (out.length < n) {
    const live = [...queues].filter(([, q]) => q.length).map(([f]) => f);
    if (!live.length) break;
    const total = live.reduce((s, f) => s + FIELD_SHARE[f], 0);
    for (const f of live) credit[f] = (credit[f] ?? 0) + FIELD_SHARE[f] / total;
    const field = live.reduce((a, b) => (credit[b] > credit[a] ? b : a));
    credit[field] -= 1;
    const q = queues.get(field)!;
    // the level furthest below its target share, among what this field has
    const deficit = (lv: Level) => LEVEL_SHARE[lv] * (out.length + 1) - levelCount[lv];
    const want = (Object.keys(LEVEL_SHARE) as Level[]).filter((lv) => q.some((l) => l.level === lv))
      .sort((a, b) => deficit(b) - deficit(a))[0];
    const idx = Math.max(0, q.findIndex((l) => l.level === want));
    const [pick] = q.splice(idx, 1);
    levelCount[pick.level] = (levelCount[pick.level] ?? 0) + 1;
    out.push(pick);
  }
  return out;
}

function cardHtml(l: IndexEntry): string {
  return `<a class="card lesson-card" href="#/lesson/${encodeURIComponent(l.id)}">
    <div class="meta"><span class="field-tag ${l.field}">${FIELD_LABEL[l.field]}</span>
      <span>${LEVEL_LABEL[l.level] ?? ""}</span>${l.tags.includes("trending") ? "<span>· in the news</span>" : ""}
      ${l.tags.includes("history") ? "<span>· history</span>" : ""}</div>
    <h3>${esc(l.title)}</h3></a>`;
}

let reloadRequested = false;

const learn: View = async (el) => {
  const [index, seen, due] = await Promise.all([loadIndex(reloadRequested), keys("seen_lessons"), dueRows()]);
  const byId = new Map(index.lessons.map((l) => [l.id, l]));
  const unseen = index.lessons.filter((l) => !seen.has(l.id));

  // keep the same feed between visits; Reload swaps it for a fresh unseen set
  let feedIds = await getPref<string[]>("feed", []);
  let feed = feedIds.map((id) => byId.get(id)).filter((l): l is IndexEntry => !!l && !seen.has(l.id));
  if (reloadRequested || feed.length < Math.min(FEED_SIZE, unseen.length)) {
    const exclude = new Set(reloadRequested ? feed.map((l) => l.id) : []);
    const kept = reloadRequested ? [] : feed;
    const keptIds = new Set(kept.map((l) => l.id));
    let pool = unseen.filter((l) => !exclude.has(l.id) && !keptIds.has(l.id));
    if (pool.length + kept.length < FEED_SIZE) pool = unseen.filter((l) => !keptIds.has(l.id)); // too few: allow repeats of the old set
    feed = [...kept, ...selectFeed(pool, FEED_SIZE - kept.length)];
    feedIds = feed.map((l) => l.id);
    await setPref("feed", feedIds);
  }
  reloadRequested = false;
  updateBadge();

  el.innerHTML = `
    <header class="page-head"><h1>Learn</h1>
      <div class="head-actions">
        <a class="btn" href="#/review">Review${due.length ? ` <span class="count">${due.length}</span>` : ""}</a>
        <a class="btn" href="#/progress">Progress</a>
      </div></header>
    <p class="sub">${index.count} lessons · ${seen.size} done · ${unseen.length} new</p>
    ${feed.length ? feed.map(cardHtml).join("") : `<p class="empty">You've read every lesson so far.</p>`}
    ${unseen.length < FEED_SIZE ? `<p class="note">New lessons generate every 3 hours.</p>` : ""}
    ${unseen.length > feed.length ? `<p style="text-align:center"><button class="btn" id="reload">↻ Reload</button></p>` : ""}
  `;
  el.querySelector("#reload")?.addEventListener("click", () => {
    reloadRequested = true;
    rerender();
  });
};
export default learn;
