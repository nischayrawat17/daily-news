# Daily News

Personal iPhone PWA with two sections:

- **News**: daily top AI/ML, robotics and quantum computing stories, each with an AI summary, a "why it matters" line and sources.
- **Learn**: an endless, no-repeat bank of lessons with diagrams, quick-check quizzes and sources. New lessons are generated every 3 hours.

Runs for $0. Hosting is GitHub Pages and jobs run on GitHub Actions.

**The LLM is optional.** By default (`LLM_BACKEND=none`), news cards show each source's own snippet and lessons are built from Wikipedia and arXiv. Plug in an LLM (local Ollama, or any OpenAI-compatible API) to add AI summaries and generated lessons. GitHub Models, the original plan, was retired on 2026-07-30.

## Setup (WSL2 / Ubuntu 22.04)

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd app && npm install
```

## Run

```bash
# News pipeline -> app/public/data/news/  (no LLM by default)
.venv/bin/python -m pipeline.news.build

# Learn pipeline -> app/public/data/learn/
.venv/bin/python -m pipeline.learn.build

# With a local LLM (needs Ollama with qwen3:8b)
LLM_BACKEND=ollama .venv/bin/python -m pipeline.news.build

# LLM smoke test
LLM_BACKEND=ollama .venv/bin/python -m pipeline.common.llm

# Tests
.venv/bin/pytest

# App
cd app
npm run dev       # dev server
npm run build     # production build -> app/dist
npm run preview   # serve the production build
```

### Pipeline env vars

| Var | Default | Purpose |
|---|---|---|
| `LLM_BACKEND` | `none` | `none`, `ollama`, or `openai` (any OpenAI-compatible API) |
| `LLM_BASE_URL` | | `openai` backend endpoint |
| `LLM_API_KEY` | | `openai` backend key. Store it as a GitHub Actions secret and never commit it. |
| `LLM_MODEL` | | `openai` backend model ID |
| `OLLAMA_MODEL` | `qwen3:8b` | `ollama` backend model |
| `MAX_REQUESTS` | `40` | Hard cap on LLM requests per run |
| `LESSONS_PER_RUN` | `8` | Lessons generated per Learn run |

## Copyright

Summaries are written in our own words and link to the original articles. Full article text is never republished. Images are Wikimedia Commons / CC-BY only, with attribution.
