from __future__ import annotations

import json

from ..integrations.base import extract_json_block
from .base import AgentHooks

PUBLISH_KEYS = {"title", "slug", "seo_title", "meta_description", "body_markdown", "cta"}


class BlogHooks(AgentHooks):
    def after_stage(self, stage, output, ws) -> list[str]:
        if stage.name != "publish":
            return []
        package = extract_json_block(output)
        if package is None:
            return ["⚠️ The publish stage had no ```json package, so nothing was exported."]
        notes = []
        missing = PUBLISH_KEYS - package.keys()
        if missing:
            notes.append(f"⚠️ Publish package is missing keys: {sorted(missing)}")
        ws.save("publish-package.json", json.dumps(package, indent=2, ensure_ascii=False))
        if body := package.get("body_markdown"):
            ws.save(f"{package.get('slug', 'post')}.md", body)
        notes.append(f"✅ Blog post package saved to {ws.ref} as publish-package.json")
        return notes
