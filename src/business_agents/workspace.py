"""A run: its brief, one document per stage (every version kept), and stage approvals.

Backed by the database (see store.py), so the CLI, the local UI and the MCP server used by
Claude Desktop all see the same runs. ``export`` writes a markdown copy to a folder.
"""

from __future__ import annotations

import re
from pathlib import Path

from .store import Run, Store

BRIEF = "00-brief.md"


def slugify(text: str, max_len: int = 50) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].rstrip("-") or "untitled"


class RunWorkspace:
    def __init__(self, store: Store, run_id: int, source: str = "cli"):
        self.store = store
        self.run_id = run_id
        self.source = source
        self.run: Run = store.get_run(run_id)  # raises KeyError for unknown ids

    @classmethod
    def create(cls, store: Store, agent_name: str, title: str, source: str = "cli") -> "RunWorkspace":
        return cls(store, store.create_run(agent_name, title, source).id, source)

    @property
    def ref(self) -> str:
        return f"run #{self.run_id}"

    # --- brief ---------------------------------------------------------------
    def save_brief(self, brief: str) -> None:
        self.save(BRIEF, brief)

    def load_brief(self) -> str:
        return self.load(BRIEF) or ""

    # --- documents -------------------------------------------------------------
    def save(self, name: str, content: str) -> str:
        """Save a new version of a document; returns a human-readable reference."""
        version = self.store.save_document(self.run_id, name, content.strip() + "\n", self.source)
        return f"{self.ref} · {name} (v{version})"

    def load(self, name: str) -> str | None:
        return self.store.load_document(self.run_id, name)

    # --- stages ----------------------------------------------------------------
    def mark_draft(self, stage_name: str) -> None:
        self.store.set_stage(self.run_id, stage_name, "draft")

    def mark_revising(self, stage_name: str, feedback: str) -> None:
        self.store.set_stage(self.run_id, stage_name, "revising", feedback)

    def mark_approved(self, stage_name: str) -> None:
        self.store.set_stage(self.run_id, stage_name, "approved")

    def is_approved(self, stage_name: str) -> bool:
        return self.store.stage_statuses(self.run_id).get(stage_name) == "approved"

    def set_status(self, status: str) -> None:
        self.store.set_run_status(self.run_id, status)

    # --- export ----------------------------------------------------------------
    def export(self, runs_dir: Path) -> Path:
        """Write the latest version of every document to runs/<agent>/<id>-<slug>/."""
        folder = Path(runs_dir) / self.run.agent / f"{self.run_id:04d}-{slugify(self.run.title)}"
        folder.mkdir(parents=True, exist_ok=True)
        for doc in self.store.list_documents(self.run_id):
            (folder / doc["name"]).write_text(self.load(doc["name"]) or "", encoding="utf-8")
        return folder
