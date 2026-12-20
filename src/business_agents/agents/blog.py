from __future__ import annotations

import json

from ..integrations.base import extract_json_block
from .base import AgentHooks

PUBLISH_KEYS = {"title", "slug", "seo_title", "meta_description", "body_markdown", "cta"}


class BlogHooks(AgentHooks):
    def after_stage(self, stage, output, ws) -> None:
        if stage.name != "publish":
            return
        package = extract_json_block(output)
        if package is None:
            print("⚠️  Publish stage had no JSON package; nothing exported.")
            return
        missing = PUBLISH_KEYS - package.keys()
        if missing:
            print(f"⚠️  Publish package is missing keys: {sorted(missing)}")
        ws.save("publish-package.json", json.dumps(package, indent=2, ensure_ascii=False))
        if body := package.get("body_markdown"):
            ws.save(f"{package.get('slug', 'post')}.md", body)
        print(f"✅ Blog post package exported to {ws.path / 'publish-package.json'}")
