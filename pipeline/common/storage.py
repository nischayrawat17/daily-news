"""Read/write JSON under app/public/data (what the app fetches)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[2] / "app" / "public" / "data"


def data_path(rel: str) -> Path:
    return DATA_DIR / rel


def read_json(rel: str, default: Any = None) -> Any:
    path = data_path(rel)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(rel: str, obj: Any) -> Path:
    """Atomic write: temp file + rename, so the app never sees a partial file."""
    path = data_path(rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.chmod(tmp, 0o644)  # mkstemp creates 0600
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path
