from __future__ import annotations

import json
import re
from typing import Protocol

_JSON_BLOCK = re.compile(r"```json\s*(.*?)```", re.DOTALL)


def extract_json_block(markdown: str) -> dict | None:
    """Return the last fenced ```json block in a markdown document, parsed, or None."""
    for raw in reversed(_JSON_BLOCK.findall(markdown)):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


class Publisher(Protocol):
    """Pushes a structured package (blog post, event listing) to an external platform."""

    name: str

    def publish(self, package: dict) -> dict: ...


class DryRunPublisher:
    """Shows what would be sent without calling any external service."""

    name = "dry-run"

    def publish(self, package: dict) -> dict:
        print(json.dumps(package, indent=2, ensure_ascii=False))
        return {"status": "dry-run", "published": False}
