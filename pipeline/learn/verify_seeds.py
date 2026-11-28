"""Check every seed title and category in topic_seeds.yaml against Wikipedia.

    python -m pipeline.learn.verify_seeds

Prints MISSING for titles with no page and REDIRECT for titles that resolve
to a different canonical page (use the canonical title in the yaml).
Exit code 1 if anything is missing.
"""
from __future__ import annotations

import sys
from pathlib import Path

import wikipediaapi
import yaml

CONFIG = Path(__file__).resolve().parents[1] / "config" / "topic_seeds.yaml"
USER_AGENT = "daily-news-learn/0.1"


def load_seeds(path: Path = CONFIG) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def wiki() -> wikipediaapi.Wikipedia:
    return wikipediaapi.Wikipedia(user_agent=USER_AGENT, language="en")


def main() -> int:
    cfg = load_seeds()
    w = wiki()
    missing = 0
    for cat in cfg["categories"]:
        page = w.page(cat["title"])
        if not page.exists():
            print(f"MISSING   {cat['title']}")
            missing += 1
    n = 0
    for field, entries in cfg["seeds"].items():
        for entry in entries:
            n += 1
            title = entry[0]
            page = w.page(title)
            if not page.exists():
                print(f"MISSING   [{field}] {title}")
                missing += 1
            elif page.title != title:
                print(f"REDIRECT  [{field}] {title} -> {page.title}")
    print(f"\n{n} seeds, {len(cfg['categories'])} categories, {missing} missing")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
