// Step 9e: spaced review with ts-fsrs.
//
// Finishing a lesson is its first review: a passed quick check (or a lesson
// read without one) rates Good; 2+ wrong rates Again, so it comes back soon.
// Reviewing = re-taking the quick check in shuffled order (or the flashcard
// for lessons without a quiz), then rating Again / Hard / Good / Easy.
import { createEmptyCard, fsrs, generatorParameters, Rating } from "ts-fsrs";
import type { Card, Grade } from "ts-fsrs";
import type { View } from "./main";
import { toast } from "./main";
import { loadLesson } from "./data";
import type { Lesson, QuizQuestion } from "./data";
import { escapeHtml as esc, renderMarkdown } from "./render";
import { all, get, put } from "./store";

const scheduler = fsrs(generatorParameters({ enable_fuzz: true }));

export interface ReviewRow { id: string; title: string; card: Card; reps: number }

export async function recordReview(lesson: { id: string; title: string }, rating: Grade): Promise<void> {
  const row = await get<ReviewRow>("fsrs_cards", lesson.id);
  const now = new Date();
  const { card } = scheduler.next(row?.card ?? createEmptyCard(now), now, rating);
  await put<ReviewRow>("fsrs_cards", { id: lesson.id, title: lesson.title, card, reps: (row?.reps ?? 0) + 1 });
  await updateBadge();
}

/** First review when a lesson is finished -- only once per lesson. */
export async function enrol(lesson: { id: string; title: string }, wrong: number): Promise<void> {
  if (await get<ReviewRow>("fsrs_cards", lesson.id)) {
    if (wrong >= 2) await recordReview(lesson, Rating.Again);
    return;
  }
  await recordReview(lesson, wrong >= 2 ? Rating.Again : Rating.Good);
}

export async function dueRows(now = new Date()): Promise<ReviewRow[]> {
  return (await all<ReviewRow>("fsrs_cards"))
    .filter((r) => new Date(r.card.due) <= now)
    .sort((a, b) => new Date(a.card.due).getTime() - new Date(b.card.due).getTime());
}

export async function updateBadge(): Promise<number> {
  const n = (await dueRows()).length;
  const tab = document.querySelector<HTMLAnchorElement>('#tabs a[data-tab="learn"]');
  if (tab) {
    tab.querySelector(".badge")?.remove();
    if (n) tab.insertAdjacentHTML("beforeend", `<span class="badge" aria-label="${n} reviews due">${n}</span>`);
  }
  return n;
}

export function shuffle<T>(xs: T[]): T[] {
  const a = [...xs];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

// ---------- quiz widget (shared with the lesson view) ----------
/** Render questions into el; calls onDone(wrongCount) once every question is answered. */
export function quizWidget(el: HTMLElement, questions: QuizQuestion[], onDone: (wrong: number) => void): void {
  let answered = 0;
  let wrong = 0;
  el.innerHTML = questions.map((q, qi) => `
    <fieldset class="quiz-q" data-q="${qi}">
      <legend>${qi + 1}. ${renderMarkdown(q.question, true)}</legend>
      ${q.choices.map((c, ci) => `<button class="choice" data-c="${ci}">${renderMarkdown(c, true)}</button>`).join("")}
      <p class="explain" hidden></p>
    </fieldset>`).join("");
  el.addEventListener("click", (e) => {
    const btn = (e.target as HTMLElement).closest<HTMLButtonElement>(".choice");
    if (!btn) return;
    const fs = btn.closest<HTMLElement>(".quiz-q")!;
    if (fs.dataset.done) return;
    fs.dataset.done = "1";
    const q = questions[Number(fs.dataset.q)];
    const picked = Number(btn.dataset.c);
    const ok = picked === q.answer_index;
    fs.querySelectorAll<HTMLButtonElement>(".choice").forEach((b, i) => {
      b.disabled = true;
      if (i === q.answer_index) b.classList.add("right");
      else if (i === picked) b.classList.add("wrong");
    });
    const ex = fs.querySelector<HTMLElement>(".explain")!;
    ex.innerHTML = `<strong>${ok ? "Correct." : "Not quite."}</strong> ${renderMarkdown(q.explanation, true)}`;
    ex.hidden = false;
    answered += 1;
    if (!ok) wrong += 1;
    if (answered === questions.length) onDone(wrong);
  });
}

/** Flip card for lessons without a quiz. onDone fires when the answer is revealed. */
export function flashcardWidget(el: HTMLElement, card: { front: string; back: string }, onDone: () => void): void {
  el.innerHTML = `<div class="flash"><p class="flash-front">${esc(card.front)}</p>
    <button class="btn" id="reveal">Show answer</button>
    <div class="flash-back prose" hidden>${renderMarkdown(card.back)}</div></div>`;
  el.querySelector("#reveal")!.addEventListener("click", (e) => {
    (e.target as HTMLElement).remove();
    el.querySelector<HTMLElement>(".flash-back")!.hidden = false;
    onDone();
  });
}

// ---------- review screen ----------
const RATINGS: [Grade, string][] = [[Rating.Again, "Again"], [Rating.Hard, "Hard"], [Rating.Good, "Good"], [Rating.Easy, "Easy"]];

async function reviewOne(el: HTMLElement, rows: ReviewRow[], i: number): Promise<void> {
  if (i >= rows.length) {
    el.innerHTML = `<header class="page-head"><h1>Review</h1></header>
      <p class="empty">All caught up. ✓<br><br><a class="btn" href="#/learn">Back to Learn</a></p>`;
    return;
  }
  const row = rows[i];
  let lesson: Lesson;
  try {
    lesson = await loadLesson(row.id);
  } catch {
    await recordReview(row, Rating.Good); // lesson file gone or offline: don't block the queue
    return reviewOne(el, rows, i + 1);
  }
  el.innerHTML = `<header class="page-head"><h1>Review</h1><span class="sub">${i + 1} / ${rows.length}</span></header>
    <h2 class="lesson-title">${esc(lesson.title)}</h2>
    <div id="check"></div>
    <div id="rate" hidden>
      <p class="sub">How well did you remember it?</p>
      <div class="rate-row">${RATINGS.map(([r, label]) => `<button class="btn" data-r="${r}">${label}</button>`).join("")}</div>
      <p><a href="#/lesson/${encodeURIComponent(lesson.id)}">Re-read the lesson</a></p>
    </div>`;
  const rate = el.querySelector<HTMLElement>("#rate")!;
  const check = el.querySelector<HTMLElement>("#check")!;
  const reveal = (suggest: Grade) => {
    rate.hidden = false;
    rate.querySelector(`[data-r="${suggest}"]`)?.classList.add("primary");
    rate.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };
  if (lesson.quiz.length) {
    quizWidget(check, shuffle(lesson.quiz), (wrong) =>
      reveal(wrong === 0 ? Rating.Good : wrong === 1 ? Rating.Hard : Rating.Again));
  } else if (lesson.cards.length) {
    flashcardWidget(check, lesson.cards[0], () => reveal(Rating.Good));
  } else {
    reveal(Rating.Good);
  }
  rate.addEventListener("click", async (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>("[data-r]");
    if (!b) return;
    await recordReview(row, Number(b.dataset.r) as Grade);
    scrollTo(0, 0);
    reviewOne(el, rows, i + 1);
  });
}

const review: View = async (el) => {
  const rows = await dueRows();
  if (!rows.length) toast("Nothing due right now");
  await reviewOne(el, rows, 0);
};
export default review;
