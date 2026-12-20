"""A run's folder on disk: the brief, one markdown file per stage, and run metadata.

Saving every stage means a run can be stopped, reviewed by a human, and resumed later.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path


def slugify(text: str, max_len: int = 50) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].rstrip("-") or "untitled"


class RunWorkspace:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)

    @classmethod
    def create(cls, runs_dir: Path, agent_name: str, title: str) -> "RunWorkspace":
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        ws = cls(Path(runs_dir) / agent_name / f"{stamp}-{slugify(title)}")
        ws.write_meta({"agent": agent_name, "title": title, "created_at": stamp, "approved_stages": []})
        return ws

    # --- brief ---------------------------------------------------------------
    @property
    def brief_path(self) -> Path:
        return self.path / "00-brief.md"

    def save_brief(self, brief: str) -> None:
        self.brief_path.write_text(brief.strip() + "\n", encoding="utf-8")

    def load_brief(self) -> str:
        return self.brief_path.read_text(encoding="utf-8") if self.brief_path.exists() else ""

    # --- stage outputs ---------------------------------------------------------
    def save(self, filename: str, content: str) -> Path:
        out = self.path / filename
        out.write_text(content.strip() + "\n", encoding="utf-8")
        return out

    def load(self, filename: str) -> str | None:
        p = self.path / filename
        return p.read_text(encoding="utf-8") if p.exists() else None

    # --- metadata ----------------------------------------------------------------
    @property
    def meta_path(self) -> Path:
        return self.path / "run.json"

    def read_meta(self) -> dict:
        return json.loads(self.meta_path.read_text(encoding="utf-8")) if self.meta_path.exists() else {}

    def write_meta(self, meta: dict) -> None:
        self.meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    def mark_approved(self, stage_name: str) -> None:
        meta = self.read_meta()
        approved = meta.setdefault("approved_stages", [])
        if stage_name not in approved:
            approved.append(stage_name)
        self.write_meta(meta)

    def is_approved(self, stage_name: str) -> bool:
        return stage_name in self.read_meta().get("approved_stages", [])
