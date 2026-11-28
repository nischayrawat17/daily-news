// Router: #/news | #/learn | #/lesson/<id> | #/review | #/progress
import "./styles.css";
import { registerSW } from "virtual:pwa-register";
import { persist } from "./store";

// autoUpdate: when a deploy ships a new app shell, activate it and reload once
registerSW({ immediate: true });

export type View = (el: HTMLElement, arg?: string) => Promise<void> | void;

const routes: Record<string, { tab: "news" | "learn"; load: () => Promise<{ default: View }> }> = {
  news: { tab: "news", load: () => import("./news") },
  learn: { tab: "learn", load: () => import("./learn") },
  lesson: { tab: "learn", load: () => import("./lesson") },
  review: { tab: "learn", load: () => import("./review") },
  progress: { tab: "learn", load: () => import("./progress") },
};

const view = document.getElementById("view")!;
const scrollMemory = new Map<string, number>();
let current = "";
let seq = 0;

async function route(): Promise<void> {
  const hash = location.hash.replace(/^#\/?/, "") || "news";
  const [name, ...rest] = hash.split("/");
  const r = routes[name] ?? routes.news;
  const my = ++seq;

  if (current) scrollMemory.set(current, scrollY);
  current = hash;
  document.querySelectorAll<HTMLAnchorElement>("#tabs a").forEach((a) => {
    if (a.dataset.tab === r.tab) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });

  view.innerHTML = `<div class="spinner" role="status" aria-label="Loading"></div>`;
  try {
    const mod = await r.load();
    if (my !== seq) return; // navigated again meanwhile
    const el = document.createElement("div");
    await mod.default(el, rest.map(decodeURIComponent).join("/"));
    if (my !== seq) return;
    view.replaceChildren(el);
    scrollTo(0, scrollMemory.get(hash) ?? 0);
  } catch (err) {
    if (my !== seq) return;
    console.error(err);
    view.innerHTML = `<p class="empty">Couldn't load this page. You might be offline.<br><br>
      <button class="btn" id="retry">Try again</button></p>`;
    view.querySelector("#retry")?.addEventListener("click", route);
  }
}

/** Re-render the current route (e.g. after pull-to-refresh or Reload). */
export const rerender = route;

export function toast(msg: string, ms = 2200): void {
  const t = document.createElement("div");
  t.className = "toast";
  t.setAttribute("role", "status");
  t.textContent = msg;
  document.body.append(t);
  setTimeout(() => t.remove(), ms);
}

addEventListener("hashchange", route);
route();
persist();
import("./review").then((m) => m.updateBadge()).catch(() => {});
