// Typed access to the JSON the pipelines publish under data/.

export type Field = "robotics" | "ai-ml" | "quantum" | "general-tech";
export type Level = "intro" | "intermediate" | "advanced";

export const FIELD_LABEL: Record<Field, string> = {
  robotics: "Robotics",
  "ai-ml": "AI/ML",
  quantum: "Quantum",
  "general-tech": "Tech",
};

export interface Link { title?: string; source?: string; url: string }

export interface NewsItem {
  id: string;
  title: string;
  url: string;
  source: string;
  published: string | null;
  fields: string[];
  bucket: Field;
  tier: "top" | "more";
  score: number;
  coverage: number;
  intersection: boolean;
  summary: string | null;
  why_it_matters: string | null;
  key_terms: string[];
  level: Level | null;
  summary_source: "llm" | "original";
  sources: Link[];
  also_covered_by: Link[];
  kind: string;
}

export interface NewsDoc {
  generated_at: string;
  date: string;
  llm: string;
  counts: Record<string, number>;
  items: NewsItem[];
}

export interface IndexEntry {
  id: string;
  title: string;
  field: Field;
  level: Level;
  tags: string[];
  mode: "extractive" | "llm";
  created: string;
}

export interface LessonIndex { updated: string; count: number; lessons: IndexEntry[] }

export interface QuizQuestion { question: string; choices: string[]; answer_index: number; explanation: string }

export interface Figure {
  file: string; src: string; page: string; description: string; author: string;
  license: string; license_url: string | null;
}

export interface Paper {
  title: string; url: string; summary: string; published: string | null; authors: string[];
  kind: "survey" | "paper";
}

export interface Lesson extends IndexEntry {
  tldr: string;
  intuition: string | null;
  diagram: string | null;
  diagram_caption: string | null;
  deeper: string | null;
  history: string | null;
  researcher_talk: {
    terms: { term: string; definition: string }[];
    open_questions?: string[];
    conversation_line?: string;
  } | null;
  real_world: string | null;
  connections: string[];
  quiz: QuizQuestion[];
  cards: { front: string; back: string }[];
  figure: Figure | null;
  further_reading: Paper[];
  sources: { title: string; url: string }[];
  attribution: { text: string; url: string; license: string; license_url: string } | null;
}

const BASE = `${import.meta.env.BASE_URL}data/`;

async function getJSON<T>(path: string, fresh = false): Promise<T> {
  // fresh: bypass the HTTP cache (the service worker is network-first anyway)
  const res = await fetch(BASE + path, { cache: fresh ? "no-cache" : "default" });
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return res.json() as Promise<T>;
}

export const loadNews = (fresh = false) => getJSON<NewsDoc>("news/latest.json", fresh);
export const loadIndex = (fresh = false) => getJSON<LessonIndex>("learn/index.json", fresh);
export const loadLesson = (id: string) => getJSON<Lesson>(`learn/lessons/${encodeURIComponent(id)}.json`);

/** norm_key from the pipeline: 'Transformer (deep learning)' == 'transformer'. */
export function normKey(title: string): string {
  return title
    .replace(/[‐-―−]/g, "-")
    .normalize("NFKD").replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/\s*\([^)]*\)/g, "")
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

export function timeAgo(iso: string | null): string {
  if (!iso) return "";
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 60) return `${Math.max(1, mins)}m ago`;
  const h = Math.round(mins / 60);
  if (h < 48) return `${h}h ago`;
  return `${Math.round(h / 24)}d ago`;
}
