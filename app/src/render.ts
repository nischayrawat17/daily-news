// markdown-it + KaTeX + MathML + Mermaid.
//
// Raw HTML is OFF in markdown-it. The only markup allowed through is MathML
// (Wikipedia formulas, rendered natively by Safari), which is cut out before
// parsing and re-inserted after a strict allow-list sanitizer.
import MarkdownIt from "markdown-it";
import katex from "katex";
import "katex/dist/katex.min.css";

const md = new MarkdownIt({ html: false, linkify: false, typographer: true, breaks: false });

// open every link in a new tab, safely
const defaultLink = md.renderer.rules.link_open ?? ((t, i, o, _e, s) => s.renderToken(t, i, o));
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet("target", "_blank");
  tokens[idx].attrSet("rel", "noopener noreferrer");
  return defaultLink(tokens, idx, options, env, self);
};

// ---------- KaTeX: $inline$ and $$display$$ ----------
type InlineRule = Parameters<typeof md.inline.ruler.after>[2];

const mathRule: InlineRule = (state, silent) => {
  const src = state.src;
  const start = state.pos;
  if (src[start] !== "$") return false;
  const display = src[start + 1] === "$";
  const open = display ? 2 : 1;
  let end = start + open;
  while ((end = src.indexOf(display ? "$$" : "$", end)) !== -1) {
    if (src[end - 1] !== "\\") break;
    end += 1;
  }
  if (end === -1) return false;
  const body = src.slice(start + open, end);
  // "$5 and $10" is money, not math: no leading/trailing space, not empty
  if (!body.trim() || (!display && (/^\s/.test(body) || /\s$/.test(body)))) return false;
  if (!silent) {
    const token = state.push("math", "", 0);
    token.content = body;
    token.markup = display ? "$$" : "$";
  }
  state.pos = end + open;
  return true;
};
md.inline.ruler.after("escape", "math", mathRule);
md.renderer.rules.math = (tokens, idx) => {
  const t = tokens[idx];
  try {
    return katex.renderToString(t.content, { displayMode: t.markup === "$$", throwOnError: false, output: "html" });
  } catch {
    return `<code>${md.utils.escapeHtml(t.content)}</code>`;
  }
};

// ---------- MathML (from Wikipedia) ----------
const MATHML_TAGS = new Set([
  "math", "mrow", "mi", "mn", "mo", "ms", "mtext", "mspace", "msup", "msub", "msubsup", "mfrac", "msqrt",
  "mroot", "mstyle", "mtable", "mtr", "mtd", "mover", "munder", "munderover", "mpadded", "mphantom",
  "menclose", "semantics", "mmultiscripts", "mprescripts", "none",
]);
const MATHML_ATTRS = new Set([
  "display", "mathvariant", "displaystyle", "scriptlevel", "stretchy", "fence", "separator", "lspace",
  "rspace", "columnalign", "linethickness", "accent", "accentunder", "notation", "symmetric", "largeop",
  "movablelimits", "minsize", "maxsize", "width",
]);
const SAFE_VALUE = /^[\w.%\- ]{0,40}$/;
const MATH_RE = /<math[\s>][\s\S]*?<\/math>/g;
const PH = (i: number) => `${i}`;
const PH_RE = /(\d+)/g;

function sanitizeMathML(fragment: string): string {
  const doc = new DOMParser().parseFromString(`<body>${fragment}</body>`, "text/html");
  const walk = (el: Element): boolean => {
    if (!MATHML_TAGS.has(el.localName)) return false;
    for (const a of Array.from(el.attributes)) {
      if (!MATHML_ATTRS.has(a.name) || !SAFE_VALUE.test(a.value)) el.removeAttribute(a.name);
    }
    for (const child of Array.from(el.children)) if (!walk(child)) child.remove();
    return true;
  };
  const root = doc.body.firstElementChild;
  return root && walk(root) ? root.outerHTML : "";
}

/** Markdown (+ $math$ + MathML) -> safe HTML. */
export function renderMarkdown(text: string | null | undefined, inline = false): string {
  if (!text) return "";
  const maths: string[] = [];
  const src = text.replace(MATH_RE, (m) => PH(maths.push(m) - 1));
  const html = inline ? md.renderInline(src) : md.render(src);
  return html.replace(PH_RE, (_, i) => sanitizeMathML(maths[Number(i)] ?? ""));
}

export function escapeHtml(s: string | null | undefined): string {
  return md.utils.escapeHtml(s ?? "");
}

// ---------- Mermaid (lazy: it's large) ----------
let mermaidReady: Promise<typeof import("mermaid").default> | null = null;
let diagramSeq = 0;

function loadMermaid() {
  mermaidReady ??= import("mermaid").then(({ default: mermaid }) => {
    const dark = matchMedia("(prefers-color-scheme: dark)").matches;
    mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: dark ? "dark" : "default",
                         fontFamily: "-apple-system, system-ui, sans-serif" });
    return mermaid;
  });
  return mermaidReady;
}

/** Render Mermaid source into el; on any failure show a collapsed note instead. */
export async function renderMermaid(el: HTMLElement, source: string): Promise<void> {
  try {
    const mermaid = await loadMermaid();
    const { svg } = await mermaid.render(`mmd-${++diagramSeq}`, source);
    el.innerHTML = svg;
  } catch (err) {
    el.innerHTML = "";
    const d = document.createElement("details");
    d.className = "diagram-error";
    d.innerHTML = `<summary>Diagram unavailable</summary><pre></pre>`;
    d.querySelector("pre")!.textContent = source;
    el.append(d);
    console.warn("mermaid render failed", err);
  }
}
